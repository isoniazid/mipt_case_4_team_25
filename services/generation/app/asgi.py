"""Точка входа контейнера: generation-сервис команды — реализация AlexR (app/alexr/: лимиты, очередь,
проверка цитат, бюджет контекста в токенах). Запуск: uvicorn app.asgi:app --port 8002

GENERATION_ENGINE оставлен как точка расширения пайплайна отбора (eval/ci.toml, [generation] engines):
сейчас реализация одна — alexr.
"""
from __future__ import annotations

import os

ENGINE = (os.environ.get("GENERATION_ENGINE") or "alexr").strip().lower()
if ENGINE != "alexr":
    raise RuntimeError(f"Неизвестный GENERATION_ENGINE={ENGINE!r}. Реализация generation одна: alexr")

from .alexr.asgi import app  # noqa: E402,F401
