"""Точка подключения вашей генерации.

Сервис (app/main.py) вызывает только GenerationEngine.generate(). Чтобы подключить своё:
  1. Напишите класс-наследник GenerationEngine (или правьте default_engine.py — это рабочий пример:
     промпт → OpenAI-совместимый LLM → разбор ссылок [n] → отказ по маркеру).
  2. Выберите его переменной GENERATION_ENGINE (или поменяйте значение по умолчанию в create_engine()).

Промпты — в папке prompts/. HTTP, валидация и замер времени — в main.py, трогать не нужно.
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from .schemas import Fragment


@dataclass
class Generation:
    status: str                      # "answered" | "insufficient_evidence" | "error"
    answer: str
    citations: list[int] = field(default_factory=list)
    model: str | None = None
    error_message: str | None = None


class GenerationEngine(ABC):
    name: str = "base"

    @property
    def llm_configured(self) -> bool:
        return False

    @property
    def model(self) -> str | None:
        return None

    @abstractmethod
    def generate(self, question: str, fragments: list[Fragment], model: str | None = None) -> Generation:
        """Сформировать ответ ТОЛЬКО по фрагментам. Нет данных — status="insufficient_evidence".
        Ошибка LLM — status="error" и error_message (не бросайте исключение наружу)."""


def create_engine() -> GenerationEngine:
    """Какой движок использовать. GENERATION_ENGINE=default (alexr запускается через app.asgi)"""
    kind = os.environ.get("GENERATION_ENGINE", "default").strip().lower()
    if kind == "default":
        from .default_engine import DefaultEngine
        return DefaultEngine()
    if kind == "alexr":
        raise ValueError("GENERATION_ENGINE=alexr — это отдельное приложение: запускайте uvicorn app.asgi:app "
                         "(так делает Dockerfile), а не app.main:app")
    raise ValueError(f"Неизвестный GENERATION_ENGINE={kind!r}. Допустимо: default, alexr")
