"""Вычисление эмбеддингов E5 через ONNX Runtime INT8."""

from pathlib import Path

import numpy as np
import onnxruntime as ort
from transformers import AutoTokenizer


class ONNXEncoder:
    """Локальный CPU-энкодер квантованной модели E5."""

    def __init__(self, model_dir):

        model_dir = Path(model_dir)
        model_path = model_dir / "model_int8.onnx"

        # Проверяем наличие подготовленной модели.
        if not model_path.is_file():
            raise FileNotFoundError(
                f"ONNX-модель не найдена: {model_path}"
            )

        # Загружаем токенизатор только из локального каталога.
        # Сетевые обращения при запуске не выполняются.
        self.tokenizer = AutoTokenizer.from_pretrained(
            str(model_dir),
            local_files_only=True
        )

        # Используем параметры CPU, проверенные в эксперименте.
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.graph_optimization_level = (
            ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        )

        self.session = ort.InferenceSession(
            str(model_path),
            sess_options=options,
            providers=["CPUExecutionProvider"]
        )

        # Фиксированные характеристики выбранной модели E5.
        self.max_tokens = 512
        self.dim = 384

    def encode(self, texts, batch_size=1):
        """Возвращает нормализованные эмбеддинги float32."""

        if type(batch_size) is not int or batch_size <= 0:
            raise ValueError("Некорректный batch_size")

        if not texts:
            return np.empty((0, self.dim), dtype=np.float32)

        embeddings = []

        for start in range(0, len(texts), batch_size):

            batch = texts[start:start + batch_size]

            # Токенизируем тексты без усечения.
            inputs = self.tokenizer(
                batch,
                padding=True,
                truncation=False,
                return_tensors="np"
            )

            # Не допускаем молчаливой потери текста.
            if inputs["input_ids"].shape[1] > self.max_tokens:
                raise ValueError(
                    "Превышен лимит токенов модели"
                )

            # Вычисляем токенные эмбеддинги.
            hidden = self.session.run(
                ["last_hidden_state"],
                {
                    "input_ids": inputs["input_ids"],
                    "attention_mask": inputs["attention_mask"]
                }
            )[0]

            # Усредняем эмбеддинги с учётом маски внимания.
            mask = inputs["attention_mask"][..., None].astype(
                np.float32
            )

            pooled = (
                (hidden * mask).sum(axis=1)
                / mask.sum(axis=1)
            )

            # Выполняем L2-нормализацию.
            norms = np.linalg.norm(
                pooled,
                axis=1,
                keepdims=True
            )

            if not np.isfinite(norms).all() or np.any(norms == 0):
                raise ValueError("Некорректные нормы эмбеддингов")

            normalized = pooled / norms

            embeddings.append(normalized)

        # Объединяем результаты обработки всех батчей.
        result = np.concatenate(embeddings).astype(
            np.float32,
            copy=False
        )

        # Проверяем размерность и корректность результата.
        if result.shape != (len(texts), self.dim):
            raise ValueError("Некорректная форма эмбеддингов")

        if not np.isfinite(result).all():
            raise ValueError("Некорректные эмбеддинги")

        return result
