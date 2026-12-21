"""Движок Retrieval с хранением индексов и поиском в OpenSearch."""

import os
import uuid
from pathlib import Path

from opensearchpy import OpenSearch, helpers

from .engine import RetrievalEngine, IndexStats, Issue, Hit
from .hybrid_retriever import (
    HYBRID_METHODS,
    load_hybrid_config,
    hybrid_search
)
from .team_engine import CONFIGS, corpus_fingerprint
from .bm25_retriever import BM25Retriever, load_documents, chunks


class OpenSearchEngine(RetrievalEngine):

    name = "opensearch"

    def __init__(self):
        # Подключаемся к серверу OpenSearch.
        self.client = OpenSearch(
            hosts=[os.environ.get(
                "OPENSEARCH_URL", "http://127.0.0.1:9200"
            )],
            timeout=60
        )

        self.prefix = os.environ.get(
            "OPENSEARCH_INDEX_PREFIX", "rag-retrieval"
        )

        # Используем существующую конфигурацию BM25.
        self.bm25 = BM25Retriever(
            CONFIGS / "bm25_config.yaml"
        )

        self.semantic = None
        self.methods = ["bm25"]

        if os.environ.get(
            "SEMANTIC_ENABLED", "true"
        ).lower() in ("1", "true", "yes"):
            from .semantic_retriever import SemanticRetriever

            self.semantic = SemanticRetriever(
                CONFIGS / "semantic_config.yaml"
            )
            self.methods.append("semantic")

        self.hybrid_config = load_hybrid_config(
            CONFIGS / "hybrid_config.yaml"
        )

        self.hybrid_enabled = (
            self.semantic is not None
            and self.bm25.size == self.semantic.size
            and self.bm25.overlap == self.semantic.overlap
        )

        default = os.environ.get("RETRIEVAL_DEFAULT_METHOD")

        if default in self.methods:
            self.methods = [
                default
            ] + [m for m in self.methods if m != default]

        self.configured_methods = list(self.methods)
        self._refresh_methods(self.configured_methods)

    def _refresh_methods(self, available):
        # Гибридные методы доступны только при наличии обоих индексов.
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

    def _alias(self, method):
        return f"{self.prefix}-{method}"

    def _mapping(self, method, metadata):
        # Общие поля поисковых индексов.
        properties = {
            "chunk_id": {"type": "keyword"},
            "doc_id": {"type": "keyword"},
            "text": {"type": "text", "index": False},
            "position": {"type": "integer"}
        }

        settings = {
            "number_of_shards": 1,
            "number_of_replicas": 0
        }

        if method == "bm25":
            settings["similarity"] = {
                "custom_bm25": {
                    "type": "BM25",
                    "k1": self.bm25.params["k1"],
                    "b": self.bm25.params["b"]
                }
            }

            properties["tokens"] = {
                "type": "text",
                "analyzer": "whitespace",
                "similarity": "custom_bm25"
            }

        else:
            settings["index.knn"] = False

            properties["embedding"] = {
                "type": "knn_vector",
                "dimension": self.semantic.dim
            }

        return {
            "settings": settings,
            "mappings": {
                "_meta": metadata,
                "properties": properties
            }
        }

    def _configuration(self, method):
        # Параметры для проверки совместимости сохранённого индекса.
        if method == "bm25":
            return {
                "size": self.bm25.size,
                "overlap": self.bm25.overlap,
                "tokenizer": self.bm25.tokenizer.__name__,
                "params": self.bm25.params
            }

        return self.semantic._metadata()

    def _build(self, name, method, records, docs, fingerprint,
               vectors=None):
        # Создаём индекс и сохраняем его метаданные.
        metadata = {
            "schema_version": 1,
            "corpus_hash": fingerprint,
            "documents_count": len(docs),
            "chunks_count": len(records),
            "configuration": self._configuration(method)
        }

        self.client.indices.create(
            index=name,
            body=self._mapping(method, metadata)
        )

        def actions():
            for i, record in enumerate(records):
                row = {
                    "chunk_id": record["chunk_id"],
                    "doc_id": record["doc_id"],
                    "text": record["text"],
                    "position": i
                }

                if method == "bm25":
                    row["tokens"] = " ".join(
                        self.bm25.tokenizer(record["text"])
                    )
                else:
                    row["embedding"] = vectors[i].tolist()

                yield {
                    "_index": name,
                    "_id": str(i),
                    "_source": row
                }

        # Загружаем чанки пакетами.
        if records:
            helpers.bulk(
                self.client,
                actions(),
                chunk_size=200,
                raise_on_error=True
            )

        self.client.indices.refresh(index=name)

        count = self.client.count(index=name)["count"]

        if count != len(records):
            raise RuntimeError("Неполная загрузка индекса")

    def reindex(self, data_dir):
        # Проверяем неизменность корпуса при индексации.
        fingerprint = corpus_fingerprint(data_dir)
        docs, raw_issues = load_documents(data_dir)
        issues = [Issue(**item) for item in raw_issues]

        generation = uuid.uuid4().hex
        created = {}
        old_indices = set()

        bm25_records = chunks(
            docs, self.bm25.size, self.bm25.overlap
        )

        try:
            name = f"{self._alias('bm25')}-{generation}"
            created["bm25"] = name

            self._build(
                name, "bm25", bm25_records,
                docs, fingerprint
            )

            if self.semantic is not None:
                try:
                    records = [
                        part
                        for chunk in chunks(
                            docs,
                            self.semantic.size,
                            self.semantic.overlap
                        )
                        for part in self.semantic.split_long_chunk(chunk)
                    ]

                    vectors = None

                    if records:
                        vectors = self.semantic._encode([
                            "passage: " + r["text"]
                            for r in records
                        ])
                        self.semantic._validate(records, vectors)

                    name = f"{self._alias('semantic')}-{generation}"
                    created["semantic"] = name

                    self._build(
                        name, "semantic", records,
                        docs, fingerprint, vectors
                    )

                except Exception as exc:
                    failed = created.pop("semantic", None)

                    if failed and self.client.indices.exists(index=failed):
                        self.client.indices.delete(index=failed)

                    issues.append(Issue(
                        file="*",
                        message=f"Семантический индекс не построен: {exc}",
                        severity="warning"
                    ))

            if corpus_fingerprint(data_dir) != fingerprint:
                raise RuntimeError(
                    "Корпус изменился во время индексации"
                )

            # Переключаем оба поисковых псевдонима одной операцией.
            actions = []

            for method in ("bm25", "semantic"):
                alias = self._alias(method)

                if self.client.indices.exists_alias(name=alias):
                    previous = self.client.indices.get_alias(name=alias)

                    for index in previous:
                        old_indices.add(index)
                        actions.append({
                            "remove": {"index": index, "alias": alias}
                        })

                if method in created:
                    actions.append({
                        "add": {
                            "index": created[method],
                            "alias": alias
                        }
                    })

            result = self.client.indices.update_aliases(
                body={"actions": actions}
            )

            if not result["acknowledged"]:
                raise RuntimeError("Переключение индексов не подтверждено")

        except Exception:
            # Удаляем незавершённые индексы, если они не опубликованы.
            for method, name in created.items():
                if (
                    self.client.indices.exists(index=name)
                    and not self.client.indices.exists_alias(
                        index=name, name=self._alias(method)
                    )
                ):
                    self.client.indices.delete(index=name)
            raise

        self._refresh_methods(created)

        # Удаляем предыдущие поколения индексов.
        for index in old_indices:
            try:
                self.client.indices.delete(index=index)
            except Exception as exc:
                issues.append(Issue(
                    file="*",
                    message=f"Не удалён старый индекс {index}: {exc}",
                    severity="warning"
                ))

        return IndexStats(
            len(docs), len(bm25_records), issues
        )

    def _load_parents(self, chunk_ids):
        # Получаем только запрошенные исходные фрагменты.
        if not chunk_ids:
            return {}

        response = self.client.search(
            index=self._alias("bm25"),
            body={
                "size": len(chunk_ids),
                "_source": ["chunk_id", "doc_id", "text"],
                "query": {
                    "terms": {"chunk_id": chunk_ids}
                }
            }
        )

        parents = {}

        for row in response["hits"]["hits"]:
            item = row["_source"]
            cid = item["chunk_id"]

            if cid in parents:
                raise RuntimeError(
                    f"Повторяющийся chunk_id: {cid}"
                )

            parents[cid] = Hit(
                chunk_id=cid,
                doc_id=item["doc_id"],
                text=item["text"],
                score=0.0
            )

        return parents

    def search(self, question, top_k, method):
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

        if method == "bm25":
            tokens = self.bm25.tokenizer(question)

            # Сохраняем повторения токенов в запросе.
            from collections import Counter

            clauses = [
                {"term": {"tokens": {
                    "value": token,
                    "boost": count
                }}}
                for token, count in Counter(tokens).items()
            ]

            # Включаем также чанки с нулевой оценкой.
            query = {
                "bool": {
                    "filter": [{"match_all": {}}],
                    "should": clauses,
                    "minimum_should_match": 0
                }
            }

        else:
            text = "query: " + question.strip()

            if len(self.semantic.tokenizer(
                text,
                add_special_tokens=True,
                truncation=False,
                verbose=False
            )["input_ids"]) > self.semantic.max_tokens:
                raise ValueError(
                    "Вопрос превышает лимит токенов модели"
                )

            vector = self.semantic._encode([text])[0]

            query = {
                "script_score": {
                    "query": {"match_all": {}},
                    "script": {
                        "source": "knn_score",
                        "lang": "knn",
                        "params": {
                            "field": "embedding",
                            "query_value": vector.tolist(),
                            "space_type": "cosinesimil"
                        }
                    }
                }
            }

        response = self.client.search(
            index=self._alias(method),
            body={
                "size": top_k,
                "_source": ["chunk_id", "doc_id", "text"],
                "query": query,
                "sort": [
                    {"_score": "desc"},
                    {"position": "asc"}
                ]
            }
        )

        return [
            Hit(
                chunk_id=h["_source"]["chunk_id"],
                doc_id=h["_source"]["doc_id"],
                text=h["_source"]["text"],
                score=(
                    2.0 * h["_score"] - 1.0
                    if method == "semantic"
                    else float(h["_score"])
                )
            )
            for h in response["hits"]["hits"]
        ]

    def save(self, index_dir):
        # Индексы уже сохранены в OpenSearch.
        # Локальный каталог необходим для запуска load() из main.py.
        Path(index_dir).mkdir(parents=True, exist_ok=True)

    def load(self, index_dir):
        # Проверяем сохранённые индексы без повторного вычисления.
        data_dir = Path(
            os.environ.get("DATA_DIR") or "data/documents"
        )

        if not data_dir.is_absolute():
            parents = Path(__file__).resolve().parents
            repo_root = parents[3] if len(parents) > 3 else Path.cwd()
            data_dir = (repo_root / data_dir).resolve()

        if not data_dir.is_dir():
            return None

        fingerprint = corpus_fingerprint(data_dir)
        metadata = {}

        for method in self.configured_methods:
            alias = self._alias(method)

            if not self.client.indices.exists_alias(name=alias):
                return None

            mappings = self.client.indices.get_mapping(index=alias)

            if len(mappings) != 1:
                return None

            meta = next(iter(mappings.values()))["mappings"].get(
                "_meta", {}
            )

            if (
                meta.get("schema_version") != 1
                or meta.get("corpus_hash") != fingerprint
                or meta.get("configuration") != self._configuration(method)
                or self.client.count(index=alias)["count"]
                    != meta.get("chunks_count")
            ):
                return None

            metadata[method] = meta

        self._refresh_methods(self.configured_methods)

        return IndexStats(
            metadata["bm25"]["documents_count"],
            metadata["bm25"]["chunks_count"]
        )
