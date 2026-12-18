import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from ..engine import Generation as TeamGeneration
from ..schemas import Fragment
from .llm import LlmClient, LlmError

PROMPTS = Path(__file__).resolve().parent / "prompts"
REFUSAL_TEXT = "В доступных источниках недостаточно сведений, чтобы достоверно ответить на этот вопрос."
REFERENCES = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
NUMBERS = re.compile(r"[+−-]?\d+(?:[.,:/–-]\d+)*")
LINKS = re.compile(r"""https?://[^\s<>"\])]+""", re.I)


class Citation(BaseModel, extra="forbid"):
    source_id: int
    quote: str


class Reply(BaseModel, extra="forbid"):
    status: Literal["answered", "insufficient_evidence"]
    answer: str
    citations: list[Citation]


@dataclass
class Generation(TeamGeneration):
    failure_reason: str | None = None


def build_context(question: str, fragments: list[Fragment], budget: int) -> dict:
    data = {"question": question, "fragments": []}
    remaining = budget - len(json.dumps(data, ensure_ascii=False).encode())
    for i, f in enumerate(fragments):
        share = remaining // (len(fragments) - i)
        limit = min(len(f.text), share)
        while limit > 0:
            item = {"source_id": f.id, "source_type": f.source_type, "text": f.text[:limit]}
            size = len(json.dumps(item, ensure_ascii=False).encode()) + 2
            if size <= share:
                data["fragments"].append(item)
                remaining -= size
                break
            limit = limit * share // size
        else:
            raise LlmError("Контекст превышает бюджет LLM.")
    return data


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
        words = c.quote.split()
        if not words or c.source_id not in visible:
            raise LlmError("LLM указала неизвестный источник или пустую цитату.")
        pattern = r"\s+".join(map(re.escape, words))
        if words[0][0].isalnum():
            pattern = r"(?<!\w)" + pattern
        if words[0][0].isdigit():
            pattern = r"(?<![+−-])(?<!\d[.,:/–-])" + pattern
        if words[-1][-1].isalnum():
            pattern += r"(?!\w)"
        if words[-1][-1].isdigit():
            pattern += r"(?![.,:/–-]\d)"
        original, limit = visible[c.source_id]
        match = re.search(pattern, original[:limit + 2])
        if not match or match.end() > limit:
            raise LlmError("Цитата LLM отсутствует в указанном фрагменте.")
        excerpts.append(match.group())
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
    name = "default"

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
            schema = Reply.model_json_schema()
            budget = self.llm.context_tokens - self.llm.max_tokens - 256
            budget -= len((self.system_prompt + self.user_template + json.dumps(schema)).encode())
            data = build_context(question, fragments, budget)
            visible = {f.id: (f.text, len(item["text"])) for f, item in zip(fragments, data["fragments"])}
            payload = json.dumps(data, ensure_ascii=False)
            raw = await self.llm.chat(self.system_prompt, self.user_template.replace("{payload}", payload),
                                      used_model, schema, end)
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
