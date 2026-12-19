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

RUN useradd --uid 1656 --create-home svc
USER svc

EXPOSE 8002
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8002/health', timeout=4)" || exit 1

# GENERATION_ENGINE выбирает реализацию: default (app.main) или alexr (app.alexr.asgi) — см. app/asgi.py
CMD ["uvicorn", "app.asgi:app", "--host", "0.0.0.0", "--port", "8002"]
