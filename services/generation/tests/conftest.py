"""Общие фикстуры контрактных тестов: сервис как его запускает контейнер (app.asgi), LLM выключена —
тесты не ходят в сеть и не тратят деньги. Тесты реализации — в tests_alexr/."""
import os

for key in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL", "GENERATION_ENGINE"):
    os.environ[key] = ""  # важнее, чем .env разработчика

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.asgi import app  # noqa: E402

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
    with TestClient(app) as c:
        yield c
