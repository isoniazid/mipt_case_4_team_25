"""HTTP-обвязка generation-сервиса. Обычно трогать не нужно — ваш код живёт в движке (engine.py).

Эндпоинты (контракт — contracts/generation.md):
  GET  /health    — готовность и какая LLM настроена
  POST /generate  — ответ по вопросу и фрагментам
Swagger: http://localhost:8002/docs
"""
from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import __version__
from .engine import GenerationEngine, create_engine
from .envfile import load_dotenv
from .schemas import GenerateRequest, GenerateResponse, HealthResponse

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("generation")


class State:
    engine: GenerationEngine


state = State()


@asynccontextmanager
async def lifespan(_: FastAPI):
    state.engine = create_engine()
    log.info("Движок: %s, LLM: %s", state.engine.name, state.engine.model if state.engine.llm_configured else "не настроена (экстрактивный режим)")
    yield


app = FastAPI(title="Generation service", version=__version__, lifespan=lifespan)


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
    e = state.engine
    return HealthResponse(engine=e.name, llm_configured=e.llm_configured, model=e.model, version=__version__)


@app.post("/generate", response_model=GenerateResponse)
def generate(body: GenerateRequest) -> GenerateResponse:
    question = body.question.strip()
    if not question:
        raise HTTPException(400, "Пустой вопрос")
    if len({f.id for f in body.fragments}) != len(body.fragments):
        raise HTTPException(400, "id фрагментов должны быть уникальны")
    started = time.perf_counter()
    g = state.engine.generate(question, body.fragments, body.model)
    valid = {f.id for f in body.fragments}
    citations = [c for c in g.citations if c in valid]  # защита от ссылок на несуществующие фрагменты
    elapsed = round((time.perf_counter() - started) * 1000, 1)
    log.info("generate status=%s model=%s fragments=%d citations=%s %.0f мс", g.status, g.model, len(body.fragments), citations, elapsed)
    return GenerateResponse(status=g.status, answer=g.answer, citations=citations, model=g.model,
                            error_message=g.error_message, elapsed_ms=elapsed)
