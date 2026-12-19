"""Общие фикстуры интеграционных тестов (участник 4).

Тесты ходят в ЗАПУЩЕННЫЙ стек через gateway — так же, как будут проверять организаторы.
Адрес — переменная RAG_BASE_URL (по умолчанию http://localhost:8000).

Что здесь есть:
  api            — клиент: api.get / api.post / api.ask (см. класс Api ниже)
  base_url       — адрес gateway
  ожидание готовности — перед первым тестом ждём, пока /health скажет index_ready=true (до 300 с)
  маркер external_failure — тесты сценария «внешний источник недоступен» (см. README.md)
"""
import json
import os
import shutil
import time
import uuid
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

BASE_URL = os.environ.get("RAG_BASE_URL", "http://localhost:8000").rstrip("/")
READY_TIMEOUT_SEC = float(os.environ.get("RAG_READY_TIMEOUT", "300"))


@dataclass
class Response:
    status_code: int
    json: Any
    elapsed_sec: float


class Api:
    """Тонкий HTTP-клиент на стандартной библиотеке (ставить requests не нужно)."""

    def __init__(self, base_url: str):
        self.base_url = base_url

    def request(self, method: str, path: str, body: Any = None, timeout: float = 90) -> Response:
        """body: dict → JSON, bytes → как есть (для проверки кривых запросов), None → без тела."""
        if body is None:
            data = None
        elif isinstance(body, bytes):
            data = body
        else:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.base_url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json; charset=utf-8"})
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                code, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            code, raw = e.code, e.read()
        elapsed = time.perf_counter() - started
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else None
        except ValueError:
            payload = raw.decode("utf-8", errors="replace")
        return Response(code, payload, elapsed)

    def get(self, path: str, **kw) -> Response:
        return self.request("GET", path, **kw)

    def post(self, path: str, body: Any = None, **kw) -> Response:
        return self.request("POST", path, body, **kw)

    def ask(self, question: str, mode: str = "local_only", **extra) -> Response:
        """POST /ask без кэша — каждый вызов реально проходит весь конвейер.
        Пайплайн (ctx.pytest в eval/pipeline/combos.py) задаёт комбинацию через RAG_RETRIEVER и RAG_LLM_MODEL —
        тогда они подставляются в каждый запрос, если тест не передал свои."""
        combo = {k: v for k, v in (("retriever", os.environ.get("RAG_RETRIEVER")),
                                   ("llm_model", os.environ.get("RAG_LLM_MODEL"))) if v}
        return self.post("/ask", {"question": question, "mode": mode, "no_cache": True, **combo, **extra})


def _wait_ready(api: Api) -> dict:
    deadline, last = time.time() + READY_TIMEOUT_SEC, "нет ответа"
    while time.time() < deadline:
        try:
            r = api.get("/health", timeout=5)
            if r.status_code == 200 and isinstance(r.json, dict):
                if r.json.get("index_ready") and not r.json.get("indexing_in_progress"):
                    return r.json
                last = f"index_ready={r.json.get('index_ready')}"
        except (urllib.error.URLError, OSError) as e:
            last = str(e)
        time.sleep(2)
    pytest.exit(f"Стек {api.base_url} не готов за {READY_TIMEOUT_SEC:.0f} с ({last}). "
                f"Поднят ли он: docker compose up -d --build ?", returncode=3)


@pytest.fixture(scope="session")
def base_url() -> str:
    return BASE_URL


@pytest.fixture(scope="session")
def api(base_url) -> Api:
    client = Api(base_url)
    _wait_ready(client)
    return client


@pytest.fixture(scope="session")
def health(api) -> dict:
    """Ответ /health на момент старта тестов."""
    return api.get("/health").json


@pytest.fixture
def needs_llm(health):
    """Тест имеет смысл только с настоящей LLM (в CI без секретов работает экстрактивный режим)."""
    if not health.get("llm_configured"):
        pytest.skip("LLM не подключена — тест проверяет поведение LLM")


REPO_ROOT = Path(__file__).resolve().parents[2]
# ./data репозитория смонтирована в retrieval-контейнер как /data/host (см. docker-compose.yml).
HOST_DATA_DIR = Path(os.environ.get("RAG_HOST_DATA_DIR", REPO_ROOT / "data"))
CONTAINER_DATA_DIR = os.environ.get("RAG_CONTAINER_DATA_DIR", "/data/host").rstrip("/")
DEMO_DIR = REPO_ROOT / "data" / "demo"
DEMO_DATASET = REPO_ROOT / "eval" / "datasets" / "demo.jsonl"


def docx_stems(folder: Path) -> set[str]:
    """doc_id, которые должны получиться из папки: имена .docx (с подпапками) без расширения."""
    return {p.stem for p in folder.rglob("*.docx") if p.is_file() and not p.name.startswith("~$")}


@pytest.fixture(scope="session")
def corpus_doc_ids(health) -> set[str] | None:
    """doc_id текущего корпуса, если папку удалось найти на диске (RAG_CORPUS_DIR → DOCS_PATH → data/documents).

    None — папку не нашли или число .docx в ней не совпало с /health (стек поднят на другой папке):
    тогда проверки «doc_id из того же корпуса» пропускаются, а не падают зря.
    """
    raw = os.environ.get("RAG_CORPUS_DIR") or os.environ.get("DOCS_PATH") or "./data/documents"
    folder = Path(raw)
    if not folder.is_absolute():
        folder = REPO_ROOT / folder
    if not folder.is_dir():
        return None
    ids = docx_stems(folder)
    return ids if ids and len(ids) == health.get("documents_indexed") else None


@pytest.fixture(scope="session")
def demo_corpus(health, corpus_doc_ids) -> set[str]:
    """Тест опирается на вопросы eval/datasets/demo.jsonl — нужен корпус data/demo (как в CI)."""
    demo = docx_stems(DEMO_DIR)
    if corpus_doc_ids is None or not demo <= corpus_doc_ids:
        pytest.skip("стек поднят не на data/demo: $env:DOCS_PATH=\"./data/demo\"; docker compose up -d")
    return demo


@pytest.fixture(scope="session")
def demo_questions() -> list[dict]:
    with DEMO_DATASET.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


@pytest.fixture
def temp_corpus(api, health):
    """Фабрика временных корпусов в ./data/_itest_*: make({"A.docx": bytes, ...}) → путь внутри контейнера.

    После теста папки удаляются, а сервис переиндексирует исходный корпус (DATA_DIR) — иначе следующие тесты
    работали бы не на тех данных.
    """
    created: list[Path] = []

    def make(files: dict[str, bytes]) -> str:
        folder = HOST_DATA_DIR / f"_itest_{uuid.uuid4().hex[:8]}"
        folder.mkdir(parents=True)
        created.append(folder)
        for name, content in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(content)
        return f"{CONTAINER_DATA_DIR}/{folder.name}"

    try:
        yield make
    finally:
        if created:
            r = api.post("/index", timeout=400)
            for folder in created:
                shutil.rmtree(folder, ignore_errors=True)
            assert r.status_code == 200, f"не удалось вернуть исходный корпус: {r.json}"
            assert r.json["documents_indexed"] == health["documents_indexed"], \
                "после теста проиндексирован не исходный корпус"


@pytest.fixture
def expected_external_status() -> str:
    """Для тестов @pytest.mark.external_failure: какой external_source.status ждать.

    CI перезапускает gateway с EXTERNAL_BASE_URL=http://127.0.0.1:1 и задаёт EXPECT_EXTERNAL=unavailable.
    Локально то же самое — см. README.md, раздел «Сбой внешнего источника».
    """
    value = os.environ.get("EXPECT_EXTERNAL")
    if not value:
        pytest.skip("задайте EXPECT_EXTERNAL (unavailable | disabled | timeout), чтобы проверить сбой внешнего источника")
    return value
