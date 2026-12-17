# Docker

Обычный запуск описан в главном [README](../README.md#1-быстрый-старт-в-docker-5-минут):
`docker compose up -d --build` из корня репозитория.

| Файл | Зачем |
|---|---|
| `Dockerfile` | Образ gateway: собирает React-клиент и ASP.NET API в один контейнер (порт 8000). |
| `build-image.ps1` | Собирает образы всех трёх сервисов с версией из `VERSION` и сохраняет в `rag-<версия>.tar` для переноса на другой сервер. |
| `../docker-compose.yml` | `gateway` + `retrieval` + `generation` и необязательный профиль `ollama` (локальная LLM). |
| `../services/*/Dockerfile` | Образы retrieval- и generation-сервисов. |

Пути внутри retrieval-контейнера фиксированы: документы — `/data/documents` (только чтение), индекс — `/data/index`
(том `rag-retrieval-index`), вся папка `data/` репозитория — `/data/host` (только чтение).

Перенос на сервер без исходников:

```powershell
powershell -File docker/build-image.ps1
```

На сервере: `docker load -i rag-<версия>.tar`, рядом положить `docker-compose.yml` и `.env` и запустить
`docker compose up -d --no-build`.
