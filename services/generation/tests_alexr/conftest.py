import asyncio
import json
import os
from functools import partial

for key in ("BASE_URL", "API_KEY", "MODEL", "TIMEOUT_SEC", "TEMPERATURE", "SEED", "MAX_TOKENS",
            "TOKEN_LIMIT_FIELD", "CONTEXT_TOKENS", "TOKENIZER", "RESPONSE_FORMAT", "REASONING_EFFORT", "ALLOWED_MODELS",
            "REQUESTS_PER_MINUTE", "REQUESTS_PER_DAY", "MAX_RESPONSE_BYTES", "CITATION_LINES", "EVIDENCE_FIRST"):
    os.environ["LLM_" + key] = ""
for key in ("MAX_CONCURRENT_GENERATIONS", "MAX_QUEUE_SIZE", "MAX_QUEUE_WAIT_SECONDS", "MAX_QUERY_LENGTH",
            "GENERATION_REQUEST_TIMEOUT_SEC", "GENERATION_MAX_BODY_BYTES", "GENERATION_MAX_FRAGMENTS",
            "CIRCUIT_BREAKER_FAILURE_THRESHOLD", "CIRCUIT_BREAKER_RECOVERY_SECONDS"):
    os.environ[key] = ""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.alexr import asgi as main
from app.alexr.default_engine import DefaultEngine

FRAGMENTS = [
    {"id": 1, "source_type": "local", "doc_id": "HR-001", "title": "Регламент отпусков",
     "text": "Ежегодный оплачиваемый отпуск составляет 28 календарных дней."},
    {"id": 2, "source_type": "local", "doc_id": "IT-002", "title": "ИБ",
     "text": "Пароль должен содержать не менее 12 символов."},
    {"id": 3, "source_type": "external", "doc_id": "Отпуск", "title": "Отпуск",
     "text": "Отпуск — время, свободное от работы.", "url": "https://ru.wikipedia.org/wiki/Отпуск"},
]


@pytest.fixture
def client():
    with TestClient(main.app) as c:
        yield c


class FakeLlm:
    def __init__(self):
        self.replies = []
        self.requests = []
        self.delay = 0

    async def __call__(self, request):
        self.requests.append((request, json.loads(request.content)))
        await asyncio.sleep(self.delay)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        code, content = reply
        body = {"choices": [{"message": {"content": content}}]} if code == 200 else {"error": content}
        return httpx.Response(code, json=body)


@pytest.fixture
def fake_llm(monkeypatch, client):
    monkeypatch.setenv("LLM_BASE_URL", "http://fake-llm/v1")
    monkeypatch.setenv("LLM_MODEL", "fake-model")
    fake = FakeLlm()
    monkeypatch.setattr("app.alexr.llm.httpx.AsyncClient",
                        partial(httpx.AsyncClient, transport=httpx.MockTransport(fake)))
    monkeypatch.setattr(main.state, "engine", DefaultEngine())
    return fake
