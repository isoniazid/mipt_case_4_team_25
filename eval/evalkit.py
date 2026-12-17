"""Общие типы для наборов проверок (eval/suites/<этап>/*.py). Только стандартная библиотека."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Record:
    """Один прогнанный вопрос: строка датасета + что ответил сервис.

    Что лежит в response, зависит от этапа:
      retrieval  — ответ POST /search retrieval-сервиса: {method, results: [{chunk_id, doc_id, rank, score, text, ...}]}
      generation — ответ POST /generate generation-сервиса: {status, answer, citations, model, error_message}
      e2e        — ответ POST /ask gateway: {status, answer, sources, retrieved, external_source, ...}
    """
    item: dict                      # строка датасета как есть (id, question, expected_doc_ids, ...)
    combo: str                      # комбинация, например "retriever=bm25" или "llm=gpt-4.1-mini"
    http_status: int | None = None
    response: dict | None = None    # JSON ответа (None, если запрос упал)
    latency_sec: float = 0.0
    error: str | None = None        # сетевая ошибка / не-JSON

    @property
    def ok(self) -> bool:
        return self.http_status == 200 and self.response is not None

    @property
    def local_retrieved(self) -> list[str]:
        """doc_id локальных документов в порядке ранга, без повторов.

        e2e: из retrieved ответа /ask; retrieval: из results ответа /search (чанки → документы)."""
        if not self.ok:
            return []
        if "results" in self.response:
            items = sorted(self.response.get("results") or [], key=lambda r: r.get("rank", 0))
        else:
            items = [r for r in sorted(self.response.get("retrieved") or [], key=lambda r: r.get("rank", 0))
                     if r.get("source_type") == "local"]
        out: list[str] = []
        for r in items:
            if r.get("doc_id") not in out:
                out.append(r.get("doc_id"))
        return out

    @property
    def source_doc_ids(self) -> list[str]:
        return [s.get("doc_id") for s in (self.response or {}).get("sources") or []]

    def label(self) -> str:
        return f'{self.item.get("id", "?")}: {self.item.get("question", "")[:80]}'


@dataclass
class Metric:
    name: str
    value: float | None             # None — нечего считать (например, нет вопросов нужного типа)
    higher_is_better: bool = True
    gate: bool = True               # участвует ли в проверке «стало хуже / не стало»
    tolerance: float = 0.02         # допустимое ухудшение относительно baseline (абсолютное)
    min_allowed: float | None = None  # жёсткие пороги независимо от baseline
    max_allowed: float | None = None
    fmt: str = "pct"                # pct | num | sec
    description: str = ""


@dataclass
class Context:
    """Что известно о прогоне, кроме ответов: этап, профиль, результат индексации (если была)."""
    stage: str
    profile: str
    health: dict = field(default_factory=dict)
    index: dict | None = None       # ответ POST /index retrieval-сервиса + "client_elapsed_sec"


@dataclass
class SuiteResult:
    metrics: list[Metric]
    failures: list[str] = field(default_factory=list)  # что показать в отчёте (вопросы-провалы и т. п.)


def ratio(hits: int, total: int) -> float | None:
    return None if total == 0 else hits / total


def normalize(text: str) -> str:
    return " ".join((text or "").lower().replace("ё", "е").split())


def percentile(values: list[float], p: float) -> float | None:
    values = sorted(values)
    return values[min(len(values) - 1, int(p * len(values)))] if values else None
