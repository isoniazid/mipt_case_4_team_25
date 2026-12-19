# Retrieval-сервис (участник 1). Сборка из корня репозитория:
#   docker compose build retrieval
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data/documents \
    INDEX_DIR=/data/index \
    MODELS_DIR=/models

WORKDIR /srv

# Устанавливаем CPU-версию PyTorch без CUDA-зависимостей.
# WITH_TORCH управляет предварительной подготовкой моделей E5.
ARG WITH_TORCH=0

RUN pip install --index-url https://download.pytorch.org/whl/cpu "torch>=2.4,<3"

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY configs ./configs

# Подготавливаем модели при сборке семантического движка.
# Исходная модель сохраняется для поддержки backend pytorch.
RUN if [ "$WITH_TORCH" = "1" ]; then \
      python app/prepare_onnx.py && \
      python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('intfloat/multilingual-e5-small', revision='614241f622f53c4eeff9890bdc4f31cfecc418b3', cache_folder='/models')"; \
    fi

RUN useradd --uid 1655 --create-home svc && mkdir -p /data/index /models && chown -R svc /data/index /models
USER svc

EXPOSE 8001
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=4)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
