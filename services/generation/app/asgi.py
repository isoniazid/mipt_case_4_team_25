"""Точка входа контейнера: выбирает реализацию сервиса по GENERATION_ENGINE.

  default — app.main (движок из engine.py / default_engine.py)
  alexr   — app.alexr.asgi (защищённый сервис AlexR: лимиты, очередь, проверка цитат)

Контракт /health и /generate у обоих одинаковый, поэтому gateway и eval не замечают разницы,
а в отчёте eval варианты различаются по полю engine из /health.
Запуск: uvicorn app.asgi:app --port 8002
"""
from __future__ import annotations

import os

ENGINE = os.environ.get("GENERATION_ENGINE", "default").strip().lower()

if ENGINE == "alexr":
    from .alexr.asgi import app  # noqa: F401
else:
    from .main import app  # noqa: F401  (неизвестное имя движка main.py отклонит с понятной ошибкой)
