"""Общие фикстуры. По умолчанию LLM выключена (тесты не ходят в сеть и не тратят деньги):
LLM подменяется фейком через фикстуру fake_llm."""
import os

for key in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
    os.environ[key] = ""  # важнее, чем .env разработчика

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from app.default_engine import DefaultEngine  # noqa: E402

FRAGMENTS = [
    {"id": 1, "source_type": "local", "doc_id": "HR-001", "title": "Регламент отпусков",
     "text": "Ежегодный оплачиваемый отпуск составляет 28 календарных дней."},
    {"id": 2, "source_type": "local", "doc_id": "IT-002", "title": "ИБ",
     "text": "Пароль должен содержать не менее 12 символов."},
    {"id": 3, "source_type": "external", "doc_id": "Отпуск", "title": "Отпуск",
     "text": "Отпуск — время, свободное от работы.", "url": "https://ru.wikipedia.org/wiki/Отпуск"},
]


@pytest.fixture(scope="session")
def client():
    with TestClient(main.app) as c:
        yield c


class FakeLlm:
    """Подменяет httpx.post: отвечает заданными строками/кодами по очереди и запоминает запросы."""

    def __init__(self):
        self.replies: list[tuple[int, str]] = []
        self.requests: list[dict] = []

    def __call__(self, url, json=None, headers=None, timeout=None):
        self.requests.append(json)
        code, content = self.replies.pop(0) if self.replies else (200, "Ответ [1]")
        body = {"choices": [{"message": {"content": content}}]} if code == 200 else {"error": content}
        return httpx.Response(code, json=body, request=httpx.Request("POST", url))


@pytest.fixture
def fake_llm(monkeypatch, client):
    monkeypatch.setenv("LLM_BASE_URL", "http://fake-llm/v1")
    monkeypatch.setenv("LLM_MODEL", "fake-model")
    fake = FakeLlm()
    monkeypatch.setattr("app.llm.httpx.post", fake)
    monkeypatch.setattr("app.llm.time.sleep", lambda _: None)
    previous = main.state.engine
    main.state.engine = DefaultEngine()
    yield fake
    main.state.engine = previous
