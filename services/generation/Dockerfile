# Generation-сервис (участник 2). Сборка из корня репозитория:
#   docker compose build generation
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY prompts ./prompts

# Cache tokenizer data during the build so the standard profiles work offline.
ENV HF_HOME=/opt/tokenizers/hf TIKTOKEN_CACHE_DIR=/opt/tokenizers/openai
RUN python -c "from app.alexr.tokens import token_counter; [token_counter(m) for m in ('gpt-4', 'gpt-4o', 'qwen3:4b', 'qwen2.5:3b')]" \
    && chmod -R a+rX /opt/tokenizers
ENV HF_HUB_OFFLINE=1

RUN useradd --uid 1656 --create-home svc
USER svc

EXPOSE 8002
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8002/health', timeout=4)" || exit 1

# GENERATION_ENGINE выбирает реализацию: default (app.main) или alexr (app.alexr.asgi) — см. app/asgi.py
CMD ["uvicorn", "app.asgi:app", "--host", "0.0.0.0", "--port", "8002"]
