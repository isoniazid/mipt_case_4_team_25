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
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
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
        """POST /ask без кэша — каждый вызов реально проходит весь конвейер."""
        return self.post("/ask", {"question": question, "mode": mode, "no_cache": True, **extra})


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
