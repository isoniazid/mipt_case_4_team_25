"""HTTP-обвязка retrieval-сервиса. Обычно трогать не нужно — ваш код живёт в движке (engine.py).

Эндпоинты (контракт — contracts/retrieval.md):
  GET  /health   — готовность
  POST /index    — полная переиндексация (синхронно)
  POST /search   — поиск чанков
Swagger: http://localhost:8001/docs
"""
from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import __version__
from .engine import IndexStats, RetrievalEngine, create_engine
from .envfile import load_dotenv
from .schemas import (ChunkResult, DocumentIssue, HealthResponse, IndexRequest, IndexResponse,
                      SearchRequest, SearchResponse)

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("retrieval")

# Локально (без Docker) пути по умолчанию — от корня репозитория: services/retrieval/app/main.py → ../../..
_parents = Path(__file__).resolve().parents
REPO_ROOT = _parents[3] if len(_parents) > 3 else Path.cwd()


def _path(env: str, default: str) -> Path:
    """Относительный путь (например, ./data/documents из .env) считается от корня репозитория."""
    p = Path(os.environ.get(env) or default)
    return p if p.is_absolute() else (REPO_ROOT / p).resolve()


DATA_DIR = _path("DATA_DIR", "data/documents")
INDEX_DIR = _path("INDEX_DIR", "data/index-retrieval")
AUTO_INDEX = os.environ.get("AUTO_INDEX_ON_START", "true").lower() in ("1", "true", "yes", "on")


class State:
    engine: RetrievalEngine
    stats: IndexStats | None = None
    lock = threading.Lock()          # reindex и search не пересекаются
    indexing = False


state = State()


def _do_reindex(data_dir: Path) -> IndexResponse:
    started = time.perf_counter()
    with state.lock:
        state.indexing = True
        try:
            stats = state.engine.reindex(data_dir)
            state.stats = stats
            try:
                INDEX_DIR.mkdir(parents=True, exist_ok=True)
                state.engine.save(INDEX_DIR)
            except Exception as e:
                log.warning("Индекс не сохранён на диск: %s", e)
        finally:
            state.indexing = False
    elapsed = time.perf_counter() - started
    log.info("Индексация %s: документов %d, чанков %d, %.1f с", data_dir, stats.documents_indexed, stats.chunks_indexed, elapsed)
    return IndexResponse(
        status="ok", documents_indexed=stats.documents_indexed, chunks_indexed=stats.chunks_indexed,
        elapsed_sec=round(elapsed, 3),
        issues=[DocumentIssue(file=i.file, doc_id=i.doc_id, severity=i.severity, message=i.message) for i in stats.issues])


def _startup_index() -> None:
    try:
        loaded = (
            state.engine.load(INDEX_DIR)
            if INDEX_DIR.exists() or state.engine.name == "opensearch"
            else None
        )
        if loaded is not None:
            state.stats = loaded
            log.info("Загружен сохранённый индекс: документов %d", loaded.documents_indexed)
            return
        if AUTO_INDEX and DATA_DIR.is_dir() and any(DATA_DIR.rglob("*.docx")):
            _do_reindex(DATA_DIR)
        else:
            log.warning("Индекса нет: положите .docx в %s и вызовите POST /index", DATA_DIR)
    except Exception:
        log.exception("Индексация при старте не удалась")


@asynccontextmanager
async def lifespan(_: FastAPI):
    state.engine = create_engine()
    log.info("Движок: %s, методы: %s. DATA_DIR=%s INDEX_DIR=%s", state.engine.name, state.engine.methods, DATA_DIR, INDEX_DIR)
    # В фоне: /health отвечает сразу, пока строится индекс
    threading.Thread(target=_startup_index, daemon=True).start()
    yield


app = FastAPI(title="Retrieval service", version=__version__, lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def _validation(_: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"status": "error", "error_message": f"Некорректный запрос: {exc.errors()}"})


@app.exception_handler(HTTPException)
async def _http(_: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"status": "error", "error_message": str(exc.detail)})


@app.exception_handler(Exception)
async def _unhandled(_: Request, exc: Exception):
    log.exception("Необработанная ошибка")
    return JSONResponse(status_code=500, content={"status": "error", "error_message": str(exc)})


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    s = state.stats
    return HealthResponse(
        engine=state.engine.name, index_ready=s is not None,
        documents_indexed=s.documents_indexed if s else 0, chunks_indexed=s.chunks_indexed if s else 0,
        indexing_in_progress=state.indexing, methods=state.engine.methods,
        default_method=state.engine.methods[0], version=__version__)


@app.post("/index", response_model=IndexResponse)
def index(body: IndexRequest | None = None) -> IndexResponse:
    data_dir = DATA_DIR
    if body and body.data_dir:
        data_dir = Path(body.data_dir)
        data_dir = data_dir if data_dir.is_absolute() else (REPO_ROOT / data_dir).resolve()
    if not data_dir.is_dir():
        raise HTTPException(400, f"Папка не найдена: {data_dir}")
    return _do_reindex(data_dir)


@app.post("/search", response_model=SearchResponse)
def search(body: SearchRequest) -> SearchResponse:
    if state.stats is None:
        raise HTTPException(503, "Индекс ещё не построен: вызовите POST /index")
    method = (body.method or state.engine.methods[0]).lower()
    if method not in state.engine.methods:
        raise HTTPException(400, f"Неизвестный method {method!r}. Доступно: {state.engine.methods}")
    question = body.question.strip()
    if not question:
        raise HTTPException(400, "Пустой вопрос")
    started = time.perf_counter()
    with state.lock:
        hits = state.engine.search(question, body.top_k, method)
    return SearchResponse(
        method=method,
        results=[ChunkResult(chunk_id=h.chunk_id, doc_id=h.doc_id, text=h.text, rank=i + 1, score=float(h.score),
                             title=h.title, section=h.section) for i, h in enumerate(hits[: body.top_k])],
        elapsed_ms=round((time.perf_counter() - started) * 1000, 1))
