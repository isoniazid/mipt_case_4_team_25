"""Контракт retrieval-сервиса (то, что gateway шлёт и ждёт в ответ).

НЕ МЕНЯЙТЕ поля без согласования с участником 3 (gateway) и участником 4 (тесты):
gateway разбирает именно эти имена. Добавлять НОВЫЕ необязательные поля — можно.
Описание с примерами: contracts/retrieval.md
"""
from pydantic import BaseModel, Field


class IndexRequest(BaseModel):
    data_dir: str | None = Field(None, description="Папка с .docx. Пусто — берётся DATA_DIR.")


class DocumentIssue(BaseModel):
    file: str
    doc_id: str | None = None
    severity: str = Field(description='"error" — документ не проиндексирован, "warning" — проиндексирован с оговоркой')
    message: str


class IndexResponse(BaseModel):
    status: str = Field(description='"ok" или "error"')
    documents_indexed: int
    chunks_indexed: int
    elapsed_sec: float
    issues: list[DocumentIssue] = []
    error_message: str | None = None


class SearchRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(5, ge=1, le=200, description="Сколько чанков вернуть")
    method: str | None = Field(None, description='Метод поиска ("bm25", "semantic", ...). Пусто — метод по умолчанию.')


class ChunkResult(BaseModel):
    chunk_id: str
    doc_id: str = Field(description="Имя файла без .docx")
    text: str
    rank: int = Field(description="1, 2, 3, ...")
    score: float
    title: str | None = None
    section: str | None = None


class SearchResponse(BaseModel):
    method: str
    results: list[ChunkResult]
    elapsed_ms: float


class HealthResponse(BaseModel):
    status: str = "ok"
    service: str = "retrieval"
    engine: str
    index_ready: bool
    documents_indexed: int
    chunks_indexed: int
    indexing_in_progress: bool
    methods: list[str]
    default_method: str
    version: str


class ErrorResponse(BaseModel):
    status: str = "error"
    error_message: str
