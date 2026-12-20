import asyncio
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from ..schemas import Fragment
from .llm import LlmClient, LlmError

PROMPTS = Path(__file__).resolve().parent / "prompts"
REFUSAL_TEXT = "В доступных источниках недостаточно сведений, чтобы достоверно ответить на этот вопрос."
REFERENCES = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
NUMBERS = re.compile(r"[+−-]?\d+(?:[.,:/–-]\d+)*")
LINKS = re.compile(r"""https?://[^\s<>"\])]+""", re.I)
SEPARATORS = {"|", "—", "–", "-", "…", "..."}   # разделители таблиц и пропусков — не слова цитаты
MIN_SEGMENT_WORDS = 3                            # кусок составной цитаты — не короче трёх слов
END_PUNCTUATION = ".,;:!?"


def quote_pattern(words: list[str], joiner: str = r"\s+") -> str:
    """Дословный кусок: слова подряд, на границах — не середина слова и не продолжение числа."""
    pattern = joiner.join(map(re.escape, words))
    if words[0][0].isalnum():
        pattern = r"(?<!\w)" + pattern
    if words[0][0].isdigit():
        pattern = r"(?<![+−-])(?<!\d[.,:/–-])" + pattern
    if words[-1][-1].isalnum():
        pattern += r"(?!\w)"
    if words[-1][-1].isdigit():
        pattern += r"(?![.,:/–-]\d)"
    return pattern


def locate_quote(quote: str, original: str, limit: int) -> list[str] | None:
    """Где цитата во фрагменте (только в видимой LLM части, original[:limit]) → найденные куски текста.

    Сначала — вся цитата одним куском. Если нет — как несколько дословных кусков ПО ПОРЯДКУ: LLM склеивает
    фразу со строкой таблицы или несколько предложений. Каждый кусок не короче MIN_SEGMENT_WORDS слов,
    знак препинания в конце куска может отличаться («нормам.» вместо «нормам:»), разделители таблиц «|»
    не считаются словами. Выдуманное слово, перестановка кусков или куски из 1–2 слов — не найдено (None)."""
    text = original[:limit + 2]
    words = quote.split()
    match = re.search(quote_pattern(words), text) if words else None
    if match and match.end() <= limit:
        return [match.group()]

    words = [w for w in words if w not in SEPARATORS]
    excerpts, pos, i = [], 0, 0
    while i < len(words):
        for j in range(len(words), i + MIN_SEGMENT_WORDS - 1, -1):   # самый длинный кусок с позиции i
            segment = words[i:j]
            last = segment[-1].rstrip(END_PUNCTUATION)
            if last:
                segment = segment[:-1] + [last]
            match = re.compile(quote_pattern(segment, r"[\s|]+")).search(text, pos)
            if match and match.end() <= limit:
                break
        else:
            return None
        excerpts.append(match.group())
        pos, i = match.end(), j
    return excerpts or None


class Citation(BaseModel, extra="forbid"):
    source_id: int
    quote: str


class Reply(BaseModel, extra="forbid"):
    status: Literal["answered", "insufficient_evidence"]
    answer: str
    citations: list[Citation]


@dataclass
class Generation:
    status: str                      # "answered" | "insufficient_evidence" | "error"
    answer: str
    citations: list[int] = field(default_factory=list)
    model: str | None = None
    error_message: str | None = None
    failure_reason: str | None = None


def fitting_prefix(text: str, fits: Callable[[str], bool]) -> str:
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if fits(text[:mid]):
            lo = mid
        else:
            hi = mid - 1
    prefix = text[:lo].rstrip()
    # Prefer a complete sentence or word close to the token-limited cut.
    start = len(prefix) * 3 // 4
    for boundary in (r"[.!?](?=\s)|\n", r"\s"):
        ends = list(re.finditer(boundary, prefix[start:]))
        if ends:
            prefix = prefix[:start + ends[-1].end()].rstrip()
            break
    return prefix


def build_context(question: str, fragments: list[Fragment], template: str, body: dict,
                  count: Callable[[str], int], window: int, output_tokens: int) -> dict[int, tuple[str, int]]:
    reserve = 256  # provider-specific chat framing and structured output overhead
    budget = window - output_tokens - reserve
    items = [{"source_id": f.id, "source_type": f.source_type, "text": f.text} for f in fragments]
    selected = items.copy()

    def measure():
        data = {"question": question, "fragments": [item for item in selected if item is not None]}
        body["messages"][-1]["content"] = template.replace("{payload}", json.dumps(data, ensure_ascii=False))
        return count(json.dumps(body, ensure_ascii=False, separators=(",", ":")))

    tokens = measure()
    if tokens > budget:
        selected = [None] * len(items)
        tokens = measure()
        if tokens <= budget:
            skipped = []
            for i, item in enumerate(items):
                selected[i] = item
                if measure() > budget:
                    selected[i] = None
                    skipped.append(i)

            # Fill the remainder with at most one prefix, preserving retrieval order.
            for i in skipped:
                def fits(prefix):
                    selected[i] = {**items[i], "text": prefix}
                    return measure() <= budget

                prefix = fitting_prefix(items[i]["text"], fits)
                if prefix and fits(prefix):
                    break
                selected[i] = None
            tokens = measure()

    visible = {f.id: (f.text, len(item["text"])) for f, item in zip(fragments, selected) if item}
    shortened = sum(length < len(text) for text, length in visible.values())
    logging.getLogger("generation.context").info(
        "prompt_tokens_estimate=%d window=%d output_reserve=%d framing_reserve=%d included=%d excluded=%d shortened=%d",
        tokens, window, output_tokens, reserve, len(visible), len(items) - len(visible), shortened)
    if not visible or tokens > budget:
        raise LlmError("Контекст превышает бюджет LLM.", "context_budget")
    return visible


def verify(reply: Reply, visible: dict[int, tuple[str, int]], model: str | None) -> Generation:
    if reply.status == "insufficient_evidence" and not reply.citations:
        return Generation(reply.status, REFUSAL_TEXT, [], model)

    answer = reply.answer.strip()
    plain = REFERENCES.sub("", answer).strip()
    if reply.status != "answered" or not plain or not reply.citations:
        raise LlmError("Ответ LLM не содержит проверяемых источников.")

    excerpts = []
    ids = []
    for c in reply.citations:
        if not c.quote.split() or c.source_id not in visible:
            raise LlmError("LLM указала неизвестный источник или пустую цитату.")
        original, limit = visible[c.source_id]
        found = locate_quote(c.quote, original, limit)
        if not found:
            raise LlmError("Цитата LLM отсутствует в указанном фрагменте.")
        excerpts += found
        ids.append(c.source_id)

    evidence = "\n".join(excerpts)
    if set(NUMBERS.findall(plain)) - set(NUMBERS.findall(evidence)):
        raise LlmError("Числа в ответе не подтверждены цитатами.")
    if {m.rstrip(".,;:") for m in LINKS.findall(plain)} - {m.rstrip(".,;:") for m in LINKS.findall(evidence)}:
        raise LlmError("Ссылки в ответе не подтверждены цитатами.")
    citations = list(dict.fromkeys(ids))
    used = {int(n) for group in REFERENCES.findall(answer) for n in group.split(",")}
    if used - set(citations):
        raise LlmError("Ответ ссылается на непроверенный источник.")
    if missing := [i for i in citations if i not in used]:
        answer += " " + "".join(f"[{i}]" for i in missing)
    return Generation("answered", answer, citations, model)


class DefaultEngine:
    name = "alexr"

    def __init__(self) -> None:
        self.llm = LlmClient()
        self.system_prompt = (PROMPTS / "system.txt").read_text(encoding="utf-8").strip()
        self.user_template = (PROMPTS / "user.txt").read_text(encoding="utf-8").strip()

    @property
    def llm_configured(self) -> bool:
        return self.llm.configured

    @property
    def model(self) -> str | None:
        return self.llm.model if self.llm.configured else "extractive"

    async def generate(self, question: str, fragments: list[Fragment], model: str | None = None,
                       deadline: float | None = None) -> Generation:
        clock = asyncio.get_running_loop().time
        end = min(deadline if deadline is not None else float("inf"), clock() + self.llm.timeout)
        fragments = [f for f in fragments if f.text.strip()]
        if not fragments:
            return Generation("insufficient_evidence", REFUSAL_TEXT, [], self.model)
        if not self.llm_configured:
            best = fragments[0]
            text = best.text if len(best.text) <= 600 else best.text[:600].rstrip() + "…"
            return Generation("answered", f"[Режим без LLM: показан наиболее релевантный фрагмент] {text} [{best.id}]",
                              [best.id], "extractive")

        used_model = model or self.llm.model
        try:
            body = self.llm.request_body(used_model, self.system_prompt, Reply.model_json_schema())
            visible = await asyncio.to_thread(build_context, question, fragments, self.user_template, body,
                                              self.llm.counters[used_model], self.llm.context_tokens,
                                              self.llm.max_tokens)
            raw = await self.llm.chat(body, end)
            reply = Reply.model_validate_json(raw, strict=True)
            result = verify(reply, visible, used_model)
            if clock() >= end:
                raise LlmError("Истекло время ожидания LLM.")
            return result
        except LlmError as e:
            return Generation("error", "", [], self.llm.model if e.reason == "model_policy" else used_model,
                              str(e), e.reason)
        except ValueError:
            return Generation("error", "", [], used_model, "Некорректный JSON ответа LLM.", "invalid_reply")
