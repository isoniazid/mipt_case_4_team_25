"""Семантический Retrieval: алгоритмы из 03_semantic_experiments.ipynb."""
import json
import os
import re
import time
from pathlib import Path
import numpy as np
import yaml
# Поддержка импорта из пакета и самостоятельного запуска
if __package__:
    from .bm25_retriever import load_documents, chunks
else:
    from bm25_retriever import load_documents, chunks

class SemanticRetriever:
    """Локальный векторный поиск с сохранением индекса на диск."""

    def __init__(self, config_path):
        # Читаем параметры из YAML; ревизия модели фиксирована.
        cfg = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))["retrieval"]
        if cfg.get("method") != "semantic":
            raise ValueError("Ожидается method: semantic")
        self.size = cfg["chunking"]["chunk_size_words"]
        self.overlap = cfg["chunking"]["overlap_ratio"]
        self.top_k = cfg.get("top_k", 5)
        opts = cfg.get("semantic", {})
        self.model_name = "intfloat/multilingual-e5-small"
        self.revision = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
        self.backend = opts.get("backend", "pytorch")

        if self.backend not in ("pytorch", "onnx_int8"):
            raise ValueError("Неизвестный semantic backend")

        self.device = opts.get("device", "cpu")
        self.batch_size = opts.get("batch_size", 16)
        if any(type(x) is not int or x <= 0 for x in (self.size, self.top_k, self.batch_size)) or not 0 <= self.overlap < 1:
            raise ValueError("Некорректные параметры конфигурации")
        # Инициализируем только выбранный backend.
        if self.backend == "onnx_int8":

            if self.device != "cpu":
                raise ValueError("ONNX INT8 поддерживает только CPU")

            if __package__:
                from .onnx_encoder import ONNXEncoder
            else:
                from onnx_encoder import ONNXEncoder

            models_dir = Path(
                os.environ.get("MODELS_DIR")
                or opts.get("models_dir")
                or "models"
            )

            model_dir = models_dir / "e5_onnx_int8"

            self.model = ONNXEncoder(model_dir)
            self.tokenizer = self.model.tokenizer
            self.max_tokens = self.model.max_tokens
            self.dim = self.model.dim

        else:
            from sentence_transformers import SentenceTransformer

            self.model = SentenceTransformer(
                self.model_name,
                revision=self.revision,
                device=self.device,
                cache_folder=os.environ.get("MODELS_DIR")
                or opts.get("models_dir")
            )

            self.tokenizer = self.model.tokenizer
            self.max_tokens = self.model.max_seq_length
            self.dim = self.model.get_sentence_embedding_dimension()
        self.records = []
        self.index = None
        self.documents_indexed = 0
        self.index_ready = False
        self.last_timing = {}
        self.indexing_time = 0.0

    def count_tokens(self, text):
        return len(
            self.tokenizer(
                "passage: " + text,
                add_special_tokens=True,
                truncation=False,
                padding=False,
                verbose=False
            )["input_ids"]
        )


    # Функция адаптивного разбиения одного чанка.
    def split_long_chunk(self, chunk):

        text = chunk["text"]

        # Если чанк соответствует ограничению модели,
        # возвращаем его без каких-либо изменений.
        if self.count_tokens(text) <= self.max_tokens:
            return [chunk.copy()]

        # Определяем координаты всех слов в исходном тексте.
        # Используем координаты, а не split/join,
        # чтобы сохранить исходные пробелы, переносы строк
        # и структуру таблиц.
        words = list(re.finditer(r"\S+", text))

        result = []
        first_word = 0

        # Последовательно формируем подчанки.
        while first_word < len(words):

            # Начальная координата очередного подчанка
            # относительно текста исходного чанка.
            start = (
                0 if first_word == 0
                else words[first_word].start()
            )

            best_end = None
            best_next_word = None

            # Последовательно добавляем слова,
            # проверяя фактическое количество токенов.
            for next_word in range(first_word + 1, len(words) + 1):

                # Определяем конечную координату подчанка.
                # Пробельные символы между словами сохраняются.
                end = (
                    words[next_word].start()
                    if next_word < len(words)
                    else len(text)
                )

                candidate = text[start:end]

                # Прекращаем расширение подчанка,
                # если достигнуто ограничение модели.
                if self.count_tokens(candidate) > self.max_tokens:
                    break

                best_end = end
                best_next_word = next_word

            # Если даже отдельное слово превышает лимит,
            # останавливаем обработку с явной ошибкой.
            # Молчаливое обрезание текста запрещено.
            if best_end is None:
                raise ValueError(
                    f"Невозможно разделить чанк "
                    f"{chunk['chunk_id']} по границам слов"
                )

            # Создаём подчанк, сохраняя исходные метаданные.
            new_chunk = chunk.copy()

            new_chunk["chunk_id"] = (
                f"{chunk['chunk_id']}_s{len(result) + 1:02d}"
            )

            new_chunk["text"] = text[start:best_end]

            # Пересчитываем координаты относительно
            # полного очищенного текста документа.
            new_chunk["start"] = chunk["start"] + start
            new_chunk["end"] = chunk["start"] + best_end

            result.append(new_chunk)

            # Переходим к следующему подчанку.
            first_word = best_next_word

        # Проверяем полное восстановление исходного текста
        # при последовательном объединении подчанков.
        assert "".join(c["text"] for c in result) == text, \
            "Обнаружена потеря исходного текста"

        return result



    def _encode(self, texts):
        # Используем выбранный механизм вычисления эмбеддингов.
        if self.backend == "onnx_int8":
            return self.model.encode(
                texts,
                batch_size=self.batch_size
            )

        # Нормализация позволяет использовать скалярное произведение.
        return self.model.encode(texts, batch_size=self.batch_size,
            normalize_embeddings=True, convert_to_numpy=True,
            show_progress_bar=False, device=self.device).astype(np.float32, copy=False)

    def _validate(self, records, vectors):
        # Проверяем согласованность массива и метаданных до замены индекса.
        if not records or vectors.shape != (len(records), self.dim) or vectors.dtype != np.float32:
            raise ValueError("Некорректная форма или тип индекса")
        if not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-5):
            raise ValueError("Некорректные эмбеддинги")
        if len({r["chunk_id"] for r in records}) != len(records):
            raise ValueError("Повторяющиеся chunk_id")
        for r in records:
            if not r["text"].strip() or not r["doc_id"] or r["start"] < 0 or r["end"] < r["start"] + len(r["text"]):
                raise ValueError("Некорректный чанк")

    def _metadata(self):
        return dict(model_name=self.model_name, model_revision=self.revision,
            backend=self.backend,
            chunk_size_words=self.size, overlap_ratio=self.overlap,
            adaptive_splitting=True, max_tokens=self.max_tokens,
            embedding_dimension=self.dim, normalized=True, dtype="float32",
            passage_prefix="passage: ", query_prefix="query: ")

    def _directory(self, index_dir):
        value = index_dir if index_dir is not None else os.environ.get("INDEX_DIR")
        if not value:
            raise ValueError("Укажите INDEX_DIR или путь к индексу")
        return Path(value)

    def load_index(self, index_dir=None):
        # Формат файлов совпадает с форматом экспериментов ноутбука.
        path = self._directory(index_dir)
        meta = json.loads((path / "index_metadata.json").read_text(encoding="utf-8"))
        for key, value in self._metadata().items():
            if meta.get(key) != value:
                raise ValueError(f"Несовместимый параметр индекса: {key}")
        records = [json.loads(line) for line in (path / "semantic_chunks.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        vectors = np.load(path / "passage_embeddings.npy", allow_pickle=False)
        self._validate(records, vectors)
        count = len({r["doc_id"] for r in records})
        if meta["documents_count"] != count or meta["chunks_count"] != len(records):
            raise ValueError("Несовпадение количества документов или чанков")
        self.records, self.index = records, vectors
        self.documents_indexed = count
        self.index_ready = True
        self.indexing_time = meta.get("indexing_time_sec", 0.0)
        return {"status": "ok", "documents_indexed": count, "chunks_indexed": len(records)}

    def save_index(self, index_dir=None):
        # Сохраняем три файла, необходимые для повторного поиска.
        if self.index is None:
            raise RuntimeError("Индекс не построен")
        path = self._directory(index_dir)
        path.mkdir(parents=True, exist_ok=True)
        np.save(path / "passage_embeddings.npy", self.index, allow_pickle=False)
        with (path / "semantic_chunks.jsonl").open("w", encoding="utf-8") as f:
            for record in self.records:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        meta = dict(self._metadata(), documents_count=self.documents_indexed,
            chunks_count=len(self.records), indexing_time_sec=self.indexing_time,
            top_k=self.top_k, batch_size=self.batch_size, device=self.device,
            similarity="cosine", index_size_mib=self.index.nbytes / 1024**2)
        (path / "index_metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def reindex(self, data_dir=None):
        """Перестраивает семантический индекс и возвращает issues."""

        started = time.perf_counter()

        # Загружаем документы по общим с BM25 правилам.
        docs, issues = load_documents(data_dir)

        # Сохраняем существующий алгоритм чанкинга
        # и адаптивного разбиения длинных чанков.
        records = [
            part
            for chunk in chunks(docs, self.size, self.overlap)
            for part in self.split_long_chunk(chunk)
        ]

        # Строим эмбеддинги только при наличии чанков.
        if records:
            vectors = self._encode([
                "passage: " + r["text"] for r in records
            ])
            self._validate(records, vectors)
        else:
            vectors = None

        # Заменяем предыдущий индекс после успешной обработки.
        self.records = records
        self.index = vectors
        self.documents_indexed = len(docs)
        self.index_ready = True
        self.indexing_time = time.perf_counter() - started

        return {
            "status": "ok",
            "documents_indexed": self.documents_indexed,
            "chunks_indexed": len(records),
            "elapsed_sec": self.indexing_time,
            "issues": issues
        }

    def search(self, question, top_k=None):
        # Интерфейс совместим с BM25; время доступно в last_timing.
        started = time.perf_counter()
        if not self.index_ready:
            raise RuntimeError("Индекс не построен")
        k = self.top_k if top_k is None else top_k
        if type(k) is not int or k <= 0 or not isinstance(question, str) or not question.strip():
            raise ValueError("Некорректный вопрос или top_k")
        if self.index is None:
            return []
        query = "query: " + question.strip()
        if len(self.tokenizer(query, add_special_tokens=True, truncation=False, verbose=False)["input_ids"]) > self.max_tokens:
            raise ValueError("Вопрос превышает лимит токенов модели")
        t = time.perf_counter()
        vector = self._encode([query])[0]
        encoded = time.perf_counter()
        scores = self.index @ vector
        ids = np.argsort(-scores, kind="stable")[:k]
        result = [dict(self.records[i], rank=j+1, score=float(scores[i]), source_type="local") for j, i in enumerate(ids)]
        end = time.perf_counter()
        self.last_timing = dict(embedding_time_ms=(encoded-t)*1000, search_time_ms=(end-encoded)*1000, total_time_ms=(end-started)*1000)
        return result
