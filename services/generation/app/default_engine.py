"""Движок по умолчанию — рабочий пример для участника 2.

С LLM (заданы LLM_BASE_URL и LLM_MODEL): промпт из prompts/ → LLM → разбор ссылок [n] → отказ по маркеру.
Без LLM: «экстрактивный» ответ — самый релевантный фрагмент как есть (чтобы всё работало без ключей).
"""
from __future__ import annotations

import re
from pathlib import Path

from .engine import Generation, GenerationEngine
from .llm import LlmClient, LlmError
from .schemas import Fragment

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
REFUSAL_MARKER = "НЕДОСТАТОЧНО_ДАННЫХ"
REFUSAL_TEXT = "В доступных источниках недостаточно сведений, чтобы достоверно ответить на этот вопрос."

_citation = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
_fragment_tag = re.compile(r"</?\s*fragments?\b[^>]*>", re.I)


def _sanitize(text: str) -> str:
    """Текст документа не должен «закрыть» тег фрагмента и выдать себя за инструкцию."""
    return _fragment_tag.sub(lambda m: m.group(0).replace("<", "‹").replace(">", "›"), text)


def _attr(s: str | None) -> str:
    return (s or "").replace('"', "'").replace("\n", " ")


def build_context(fragments: list[Fragment]) -> str:
    parts = []
    for f in fragments:
        head = f'<fragment id="{f.id}" source="{f.source_type}" doc_id="{_attr(f.doc_id)}" title="{_attr(f.title)}"'
        if f.section:
            head += f' section="{_attr(f.section)}"'
        parts.append(f"{head}>\n{_sanitize(f.text)}\n</fragment>")
    return "\n".join(parts)


def parse_citations(text: str, valid_ids: set[int]) -> list[int]:
    seen: list[int] = []
    for m in _citation.finditer(text):
        for s in m.group(1).split(","):
            n = int(s.strip())
            if n in valid_ids and n not in seen:
                seen.append(n)
    return seen


class DefaultEngine(GenerationEngine):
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

    def generate(self, question: str, fragments: list[Fragment], model: str | None = None) -> Generation:
        if not fragments:
            return Generation("insufficient_evidence", REFUSAL_TEXT, [], self.model)
        if not self.llm.configured:
            return self._extractive(fragments)

        used_model = model or self.llm.model
        user = self.user_template.replace("{context}", build_context(fragments)).replace("{question}", _sanitize(question))
        try:
            raw = self.llm.chat(self.system_prompt, user, used_model)
        except LlmError as e:
            return Generation("error", "", [], used_model, str(e))

        without_marker = raw.replace(REFUSAL_MARKER, "").strip(" .\n—-:")
        if REFUSAL_MARKER in raw and (raw.startswith(REFUSAL_MARKER) or len(without_marker) < 20):
            return Generation("insufficient_evidence", REFUSAL_TEXT, [], used_model)

        citations = parse_citations(raw, {f.id for f in fragments})
        if not citations:  # модель не сослалась ни на что — считаем опорой два лучших фрагмента
            citations = [f.id for f in fragments[:2]]
        return Generation("answered", raw, citations, used_model)

    @staticmethod
    def _extractive(fragments: list[Fragment]) -> Generation:
        best = fragments[0]
        text = best.text if len(best.text) <= 600 else best.text[:600].rstrip() + "…"
        return Generation("answered", f"[Режим без LLM: показан наиболее релевантный фрагмент] {text} [{best.id}]",
                          [best.id], "extractive")
