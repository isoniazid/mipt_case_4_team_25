"""Контракт generation-сервиса (то, что gateway шлёт и ждёт в ответ).

НЕ МЕНЯЙТЕ поля без согласования с участником 3 (gateway) и участником 4 (тесты).
Добавлять НОВЫЕ необязательные поля — можно. Описание с примерами: contracts/generation.md
"""
from typing import Literal

from pydantic import BaseModel, Field


class Fragment(BaseModel):
    id: int = Field(description="Номер фрагмента: ответ ссылается на него как [id]")
    source_type: Literal["local", "external"]
    doc_id: str = Field(description="Для local — имя файла без .docx, для external — заголовок статьи")
    title: str | None = None
    section: str | None = None
    text: str
    url: str | None = None


class GenerateRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    fragments: list[Fragment] = Field(description="Найденные фрагменты, от самого релевантного. Может быть пустым.")
    model: str | None = Field(None, description="Переопределить LLM_MODEL для этого запроса (эксперименты)")


class GenerateResponse(BaseModel):
    status: Literal["answered", "insufficient_evidence", "error"]
    answer: str = Field(description="Текст ответа со ссылками [id] на фрагменты")
    citations: list[int] = Field(description="id фрагментов, на которые опирается ответ, в порядке важности")
    model: str | None = Field(None, description="Чем сгенерирован ответ (имя LLM или 'extractive')")
    error_message: str | None = None
    elapsed_ms: float = 0


class HealthResponse(BaseModel):
    status: str = "ok"
    service: str = "generation"
    engine: str
    llm_configured: bool
    model: str | None
    version: str
