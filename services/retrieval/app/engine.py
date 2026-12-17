"""Точка подключения вашего поиска.

Сервис (app/main.py) ничего не знает о том, КАК вы ищете: он вызывает только методы
класса RetrievalEngine ниже. Чтобы подключить свой код:

  1. Положите свои модули в app/ (например, app/bm25_retriever.py).
  2. Напишите класс-наследник RetrievalEngine — готовый пример для
     bm25_retriever.py / semantic_retriever.py лежит в app/team_engine.py.
  3. Выберите движок переменной окружения RETRIEVAL_ENGINE (или поменяйте
     значение по умолчанию в create_engine()).

HTTP, валидация, блокировки, автоиндексация при старте — уже в main.py, их трогать не нужно.
"""
from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Issue:
    """Проблема с документом при индексации (попадает в отчёт /index)."""
    file: str
    message: str
    severity: str = "warning"  # "error" — документ пропущен, "warning" — проиндексирован с оговоркой
    doc_id: str | None = None


@dataclass
class IndexStats:
    """Что вернуть из reindex()/load()."""
    documents_indexed: int
    chunks_indexed: int
    issues: list[Issue] = field(default_factory=list)


@dataclass
class Hit:
    """Один найденный чанк. rank проставит сервис сам — возвращайте в порядке убывания релевантности."""
    chunk_id: str
    doc_id: str
    text: str
    score: float
    title: str | None = None
    section: str | None = None


class RetrievalEngine(ABC):
    """Интерфейс движка поиска. Все методы вызываются из одного потока за раз
    (reindex и search не пересекаются — об этом заботится main.py)."""

    #: Имя движка — видно в /health
    name: str = "base"
    #: Какие методы поиска умеет движок; первый — метод по умолчанию
    methods: list[str] = ["bm25"]

    @abstractmethod
    def reindex(self, data_dir: Path) -> IndexStats:
        """Полностью перестроить индекс по всем .docx в data_dir (рекурсивно).
        doc_id = имя файла без .docx. Плохие файлы — не падать, а записать в issues."""

    @abstractmethod
    def search(self, question: str, top_k: int, method: str) -> list[Hit]:
        """Вернуть до top_k лучших чанков, от лучшего к худшему."""

    def save(self, index_dir: Path) -> None:
        """Сохранить индекс на диск (необязательно). Вызывается после успешного reindex."""

    def load(self, index_dir: Path) -> IndexStats | None:
        """Загрузить сохранённый индекс при старте (необязательно). None — индекса нет."""
        return None


def create_engine() -> RetrievalEngine:
    """Какой движок использовать. RETRIEVAL_ENGINE=simple | team"""
    kind = os.environ.get("RETRIEVAL_ENGINE", "simple").strip().lower()
    if kind == "team":
        from .team_engine import TeamEngine
        return TeamEngine()
    if kind == "simple":
        from .simple_engine import SimpleBm25Engine
        return SimpleBm25Engine()
    raise ValueError(f"Неизвестный RETRIEVAL_ENGINE={kind!r}. Допустимо: simple, team")
