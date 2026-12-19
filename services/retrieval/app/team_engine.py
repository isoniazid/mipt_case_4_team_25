"""Движок участника 1: адаптер модулей bm25_retriever.py и semantic_retriever.py к интерфейсу RetrievalEngine.

Адаптер только переводит интерфейс reindex()/search() модулей в интерфейс RetrievalEngine.
Логику поиска меняйте в самих модулях. SEMANTIC_ENABLED=false — только BM25 (без модели E5).
"""
from __future__ import annotations

import os
import hashlib
import shutil
from pathlib import Path

from .engine import Hit, IndexStats, Issue, RetrievalEngine
from .hybrid_retriever import (
    HYBRID_METHODS,
    load_hybrid_config,
    hybrid_search
)

CONFIGS = Path(__file__).resolve().parent.parent / "configs"


def corpus_fingerprint(data_dir: Path) -> str:
    # Проверяем существование каталога документов.
    root = Path(data_dir)

    if not root.is_dir():
        raise ValueError(f"Каталог не существует: {root}")

    digest = hashlib.sha256()

    # Отбираем документы по правилам общего загрузчика.
    paths = sorted(
        p for p in root.rglob("*")
        if p.is_file()
        and p.suffix.lower() == ".docx"
        and "__MACOSX" not in p.parts
        and not p.name.startswith("._")
    )

    for p in paths:
        # Учитываем относительный путь документа.
        relative = p.relative_to(root).as_posix().encode("utf-8")
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)

        # Рассчитываем контрольную сумму содержимого файла.
        file_digest = hashlib.sha256()

        with p.open("rb") as f:
            for block in iter(lambda: f.read(1024 * 1024), b""):
                file_digest.update(block)

        digest.update(file_digest.digest())

    return digest.hexdigest()


class TeamEngine(RetrievalEngine):
    name = "team"
    # Первый — метод по умолчанию. Можно поменять порядок через RETRIEVAL_DEFAULT_METHOD.
    methods = ["bm25", "semantic"]

    def __init__(self) -> None:
        from .bm25_retriever import BM25Retriever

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

        self.configured_methods = list(self.methods)

        self.hybrid_config = load_hybrid_config(
            CONFIGS / "hybrid_config.yaml"
        )

        self.hybrid_enabled = (
            self.semantic is not None
            and self.bm25.size == self.semantic.size
            and self.bm25.overlap == self.semantic.overlap
        )

        self._refresh_methods(self.configured_methods)
        self.corpus_hash = None

    def _refresh_methods(self, available):
        self.methods = [
            m for m in self.configured_methods
            if m in available
        ]

        if (
            self.hybrid_enabled
            and "bm25" in self.methods
            and "semantic" in self.methods
        ):
            self.methods.extend(HYBRID_METHODS)

        default = os.environ.get("RETRIEVAL_DEFAULT_METHOD")

        if default in self.methods:
            self.methods = [
                default
            ] + [m for m in self.methods if m != default]

    def reindex(self, data_dir: Path) -> IndexStats:
        # Строим индекс BM25 и получаем проблемы документов.
        self.corpus_hash = None
        hash_before = corpus_fingerprint(data_dir)
        info = self.bm25.reindex(str(data_dir))
        issues = [Issue(**item) for item in info["issues"]]

        self._refresh_methods(self.configured_methods)

        if self.semantic is not None:
            # Исключаем использование предыдущего индекса.
            self.semantic.index = None
            self.semantic.records = []
            self.semantic.documents_indexed = 0
            self.semantic.index_ready = False

            try:
                self.semantic.reindex(str(data_dir))
            except Exception as exc:
                # При сбое E5 сохраняем доступность BM25.
                self.methods = ["bm25"]
                issues.append(Issue(
                    file="*",
                    message=f"Семантический индекс не построен: {exc}",
                    severity="warning"
                ))

        # Сохраняем контрольную сумму только при неизменном корпусе.
        hash_after = corpus_fingerprint(data_dir)

        if hash_before == hash_after:
            self.corpus_hash = hash_after
        else:
            issues.append(Issue(
                file="*",
                message="Корпус изменился во время индексации",
                severity="warning"
            ))

        return IndexStats(
            info["documents_indexed"],
            info["chunks_indexed"],
            issues
        )

    def _load_parents(self, chunk_ids):
        wanted = set(chunk_ids)

        return {
            r["chunk_id"]: Hit(
                chunk_id=r["chunk_id"],
                doc_id=r["doc_id"],
                text=r["text"],
                score=0.0,
                title=r.get("title"),
                section=r.get("section")
            )
            for r in self.bm25.records
            if r["chunk_id"] in wanted
        }

    def search(self, question: str, top_k: int, method: str) -> list[Hit]:
        # Выбираем явно запрошенный метод поиска.
        if method not in self.methods:
            raise ValueError(f"Недоступный метод: {method}")

        if method in HYBRID_METHODS:
            return hybrid_search(
                question,
                top_k,
                method,
                self.hybrid_config,
                self.search,
                self._load_parents
            )

        retriever = self.semantic if method == "semantic" else self.bm25
        rows = retriever.search(question, top_k)

        return [
            Hit(
                chunk_id=r["chunk_id"],
                doc_id=r["doc_id"],
                text=r["text"],
                score=float(r["score"]),
                title=r.get("title"),
                section=r.get("section")
            )
            for r in rows
        ]

    def save(self, index_dir: Path) -> None:
        # Удаляем предыдущий сохранённый семантический индекс,
        # чтобы при перезапуске не загрузить устаревшие данные.
        sem_dir = index_dir / "semantic"

        if sem_dir.exists():
            shutil.rmtree(sem_dir)

        # Сохраняем только актуальный непустой индекс E5.
        if (
            self.semantic is not None
            and self.semantic.index_ready
            and self.semantic.index is not None
            and "semantic" in self.methods
        ):
            if self.corpus_hash is not None:
                self.semantic.save_index(str(sem_dir))
                (sem_dir / "corpus.sha256").write_text(
                    self.corpus_hash,
                    encoding="utf-8"
                )

    def load(self, index_dir: Path) -> IndexStats | None:
        # Определяем путь к текущему корпусу документов.
        repo_root = Path(__file__).resolve().parents
        base = repo_root[3] if len(repo_root) > 3 else Path.cwd()

        data_dir = Path(os.environ.get("DATA_DIR", "data/documents"))

        if not data_dir.is_absolute():
            data_dir = base / data_dir

        sem_dir = index_dir / "semantic"
        hash_path = sem_dir / "corpus.sha256"

        if self.semantic is not None:
            # При отсутствии индекса или контрольной суммы
            # требуется полная переиндексация.
            if not (sem_dir / "index_metadata.json").is_file():
                return None

            if not hash_path.is_file():
                return None

            try:
                current_hash = corpus_fingerprint(data_dir)
                saved_hash = hash_path.read_text(
                    encoding="utf-8"
                ).strip()

                # Не загружаем индекс другого корпуса.
                if current_hash != saved_hash:
                    return None

                self.semantic.load_index(str(sem_dir))

            except Exception:
                # Некорректный сохранённый индекс
                # должен быть построен заново.
                return None

        # Индекс BM25 перестраиваем из текущих документов.
        info = self.bm25.reindex(str(data_dir))
        issues = [Issue(**item) for item in info["issues"]]

        if self.semantic is not None:
            self.corpus_hash = current_hash

        self._refresh_methods(self.configured_methods)

        return IndexStats(
            info["documents_indexed"],
            info["chunks_indexed"],
            issues
        )
