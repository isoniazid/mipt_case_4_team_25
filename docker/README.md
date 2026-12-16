# Docker

Обычный запуск описан в главном [README](../README.md#1-быстрый-старт-в-docker-5-минут):
`docker compose up -d --build` из корня репозитория.

| Файл | Зачем |
|---|---|
| `Dockerfile` | Образ: собирает React-клиент и ASP.NET API в один контейнер (порт 8000). |
| `entrypoint.sh` | Отдаёт том с индексом `/data/index` пользователю приложения и запускает его не от root. |
| `build-image.ps1` | Собирает образ `rag-kb:<версия>` (версия из `VERSION`) и сохраняет в `rag-kb-<версия>.tar` для переноса на другой сервер. |
| `../docker-compose.yml` | Сервис `rag` + необязательный профиль `ollama` (локальные LLM и эмбеддинги). |

Внутри контейнера пути фиксированы: документы — `/data/documents` (только чтение), индекс — `/data/index`
(том `rag-index`), вся папка `data/` репозитория — `/data/host` (только чтение).

Перенос на сервер без исходников:

```powershell
powershell -File docker/build-image.ps1
```

На сервере: `docker load -i rag-kb-<версия>.tar`, затем `docker run -d -p 8000:8000 --env-file .env -v /путь/к/docx:/data/documents:ro -v rag-index:/data/index rag-kb:latest`.
