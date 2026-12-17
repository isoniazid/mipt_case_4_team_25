"""Адаптер для модулей участника 1 (ветка Zmeypython, папка retrieval/).

Как включить:
  1. Скопируйте в services/retrieval/app/:   bm25_retriever.py, semantic_retriever.py
     и в services/retrieval/configs/:          bm25_config.yaml, semantic_config.yaml
  2. Раскомментируйте зависимости в services/retrieval/requirements.txt
  3. Запускайте с RETRIEVAL_ENGINE=team (в docker-compose.yml или .env)

Адаптер только переводит интерфейс reindex()/search() ваших классов в интерфейс RetrievalEngine.
Логику поиска меняйте в самих модулях — сюда лезть не нужно.
"""
from __future__ import annotations

import os
from pathlib import Path

from .engine import Hit, IndexStats, Issue, RetrievalEngine

CONFIGS = Path(__file__).resolve().parent.parent / "configs"


class TeamEngine(RetrievalEngine):
    name = "team"
    # Первый — метод по умолчанию. Можно поменять порядок через RETRIEVAL_DEFAULT_METHOD.
    methods = ["bm25", "semantic"]

    def __init__(self) -> None:
        from .bm25_retriever import BM25Retriever  # импорт здесь, чтобы simple-движок работал без этих зависимостей

        self.bm25 = BM25Retriever(str(CONFIGS / "bm25_config.yaml"))
        self.semantic = None
        if os.environ.get("SEMANTIC_ENABLED", "true").lower() in ("1", "true", "yes"):
            from .semantic_retriever import SemanticRetriever
            self.semantic = SemanticRetriever(str(CONFIGS / "semantic_config.yaml"))  # загружает модель E5 (MODELS_DIR)
        else:
            self.methods = ["bm25"]
        default = os.environ.get("RETRIEVAL_DEFAULT_METHOD")
        if default in self.methods:
            self.methods = [default] + [m for m in self.methods if m != default]

    def reindex(self, data_dir: Path) -> IndexStats:
        # TODO(участник 1): сейчас BM25Retriever.reindex падает целиком на первом плохом файле
        # (пустой/повторяющийся doc_id). По контракту плохие файлы надо пропускать и писать в issues.
        info = self.bm25.reindex(str(data_dir))
        issues: list[Issue] = []
        if self.semantic is not None:
            try:
                self.semantic.reindex(str(data_dir))
            except Exception as e:  # семантика не должна ломать BM25
                issues.append(Issue("*", f"Семантический индекс не построен: {e}", "warning"))
        return IndexStats(info["documents_indexed"], info["chunks_indexed"], issues)

    def search(self, question: str, top_k: int, method: str) -> list[Hit]:
        retriever = self.semantic if method == "semantic" and self.semantic is not None else self.bm25
        rows = retriever.search(question, top_k)
        return [Hit(chunk_id=r["chunk_id"], doc_id=r["doc_id"], text=r["text"], score=float(r["score"]),
                    title=r.get("title"), section=r.get("section")) for r in rows]

    def save(self, index_dir: Path) -> None:
        if self.semantic is not None and self.semantic.index is not None:
            self.semantic.save_index(str(index_dir / "semantic"))

    def load(self, index_dir: Path) -> IndexStats | None:
        # BM25 строится за секунды, а эмбеддинги — долго, поэтому с диска грузим только семантику,
        # а BM25 перестраиваем. Если документы в DATA_DIR поменялись — вызовите POST /index.
        sem_dir = index_dir / "semantic"
        if self.semantic is not None and not (sem_dir / "index_metadata.json").exists():
            return None
        info = self.bm25.reindex(os.environ.get("DATA_DIR"))
        if self.semantic is not None:
            self.semantic.load_index(str(sem_dir))
        return IndexStats(info["documents_indexed"], info["chunks_indexed"])
