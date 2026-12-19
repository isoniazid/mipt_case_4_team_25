from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .. import __version__
from ..envfile import load_dotenv
from ..schemas import GenerateRequest, GenerateResponse, HealthResponse
from .admission import Admission, GenerationAdmission
from .default_engine import DefaultEngine

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("generation")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
state = SimpleNamespace()


@asynccontextmanager
async def lifespan(app: FastAPI):
    state.engine = DefaultEngine()
    app.state.admission = Admission()
    log.info("Движок: %s, LLM настроена: %s", state.engine.name, state.engine.llm_configured)
    yield


app = FastAPI(title="Generation service", version=__version__, lifespan=lifespan)
app.add_middleware(GenerationAdmission)


@app.exception_handler(RequestValidationError)
async def _validation(request: Request, _: RequestValidationError):
    request.app.state.admission.reject("invalid_request")
    return JSONResponse(status_code=400, content={"status": "error", "error_message": "Некорректный запрос Generation."})


@app.exception_handler(HTTPException)
async def _http(request: Request, exc: HTTPException):
    request.app.state.admission.reject("invalid_request")
    return JSONResponse(status_code=exc.status_code, content={"status": "error", "error_message": "Некорректный запрос Generation."})


@app.exception_handler(Exception)
async def _unhandled(_: Request, exc: Exception):
    log.error("Необработанная ошибка Generation (%s)", type(exc).__name__)
    return JSONResponse(status_code=500, content={"status": "error", "error_message": "Внутренняя ошибка Generation."})


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    e = state.engine
    return HealthResponse(engine=e.name, llm_configured=e.llm_configured, model=e.model, version=__version__)


@app.post("/generate", response_model=GenerateResponse)
async def generate(body: GenerateRequest, request: Request) -> GenerateResponse | JSONResponse:
    question = body.question.strip()
    gate = request.app.state.admission
    if (not question or len(body.question) > gate.max_question or len(body.fragments) > gate.max_fragments
            or len({f.id for f in body.fragments}) != len(body.fragments)):
        raise HTTPException(400)
    try:
        g = await state.engine.generate(question, body.fragments, body.model, request.state.generation_deadline)
    except Exception as exc:
        gate.reject("internal_error")
        return await _unhandled(request, exc)
    valid = {f.id for f in body.fragments}
    citations = [c for c in g.citations if c in valid]  # защита от ссылок на несуществующие фрагменты
    elapsed = round((asyncio.get_running_loop().time() - request.state.generation_started) * 1000, 1)
    if g.failure_reason:
        gate.reject(g.failure_reason)
    gate.completed(g.status, elapsed)
    return GenerateResponse(status=g.status, answer=g.answer, citations=citations, model=g.model,
                            error_message=g.error_message, elapsed_ms=elapsed)
