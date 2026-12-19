import os
import tempfile
from pathlib import Path

import torch
import onnx

from transformers import AutoModel, AutoTokenizer
from onnxruntime.quantization import quantize_dynamic, QuantType


# Фиксируем модель и ревизию для воспроизводимости
MODEL_NAME = "intfloat/multilingual-e5-small"
MODEL_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"


class E5ExportWrapper(torch.nn.Module):
    """Обёртка для экспорта скрытых состояний E5."""

    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, input_ids, attention_mask):
        return self.model(
            input_ids=input_ids,
            attention_mask=attention_mask,
            return_dict=True
        ).last_hidden_state


def prepare_onnx():

    # Определяем каталог хранения моделей
    models_dir = Path(os.environ.get("MODELS_DIR", "models"))
    target_dir = models_dir / "e5_onnx_int8"

    target_dir.mkdir(parents=True, exist_ok=True)

    # Загружаем токенизатор и исходную модель
    tokenizer = AutoTokenizer.from_pretrained(
        MODEL_NAME,
        revision=MODEL_REVISION,
        cache_dir=str(models_dir)
    )

    model = AutoModel.from_pretrained(
        MODEL_NAME,
        revision=MODEL_REVISION,
        cache_dir=str(models_dir),
        attn_implementation="eager"
    ).cpu().eval()

    export_model = E5ExportWrapper(model).eval()

    # Подготавливаем пример входных данных
    inputs = tokenizer(
        ["passage: Тестовый документ для экспорта модели."],
        return_tensors="pt"
    )

    # Промежуточную модель FP32 храним во временном каталоге
    with tempfile.TemporaryDirectory() as tmp:

        fp32_path = Path(tmp) / "model.onnx"
        int8_path = target_dir / "model_int8.onnx"

        # Экспортируем модель с динамическими размерами входов
        with torch.no_grad():

            torch.onnx.export(
                export_model,
                (
                    inputs["input_ids"],
                    inputs["attention_mask"]
                ),
                str(fp32_path),
                input_names=["input_ids", "attention_mask"],
                output_names=["last_hidden_state"],
                dynamic_axes={
                    "input_ids": {
                        0: "batch",
                        1: "sequence"
                    },
                    "attention_mask": {
                        0: "batch",
                        1: "sequence"
                    },
                    "last_hidden_state": {
                        0: "batch",
                        1: "sequence"
                    }
                },
                opset_version=17,
                dynamo=False
            )

        # Проверяем корректность модели FP32
        onnx.checker.check_model(str(fp32_path))

        # Выполняем динамическое квантование весов MatMul
        quantize_dynamic(
            model_input=str(fp32_path),
            model_output=str(int8_path),
            weight_type=QuantType.QInt8,
            per_channel=True,
            op_types_to_quantize=["MatMul"]
        )

        # Проверяем корректность квантованной модели
        onnx.checker.check_model(str(int8_path))

    # Сохраняем токенизатор исходной ревизии
    tokenizer.save_pretrained(target_dir)

    print("ONNX INT8 model prepared:", target_dir)


if __name__ == "__main__":
    prepare_onnx()
