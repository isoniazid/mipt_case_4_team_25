# База знаний: поиск и ответы с источниками (RAG)

Кейс № 4 — «Интеллектуальная система поиска и ответов по базе знаний (RAG) с внешним источником».

Сервис читает `.docx`-документы из папки, режет их на фрагменты, индексирует и отвечает на вопросы
**со ссылками на источники**. Если ответа в документах нет — честно отказывается
(`insufficient_evidence`). Умеет подключать Википедию и продолжает работать, когда она недоступна.
Набор документов меняется **только путём к папке** — код трогать не нужно.

- **Gateway:** .NET 10 (ASP.NET Core) — API по контракту проверки: `GET /health`, `POST /index`, `POST /ask`.
- **Retrieval-сервис** (Python, участник 1) — чтение `.docx`, индекс и поиск;
  **generation-сервис** (Python, участник 2) — LLM, ответ со ссылками и отказы. Gateway собирает их в один API.
- **Фронтенд:** React + Vite + Chakra UI (собирается в контейнер gateway).
- **Swagger:** `/docs` — там можно потыкать все методы руками.
- **LLM:** любой OpenAI-совместимый API (ProxyAPI, OpenAI, OpenRouter, шлюз организатора, Ollama, vLLM).
  Без LLM сервис тоже работает — вместо сгенерированного ответа показывает самый релевантный фрагмент.

  **Где искать итоговые артефакты с метриками: eval/reports/dataset_A_2026-12-21_alexr**

---

## Для команды: кто где пишет код

| Участник | Зона | Где код | Гайд |
|---|---|---|---|
| 1 | Данные, индексация, поиск | `services/retrieval` | [services/retrieval/README.md](services/retrieval/README.md) |
| 2 | LLM, промпты, цитаты, отказы | `services/generation` | [services/generation/README.md](services/generation/README.md) |
| 3 | Gateway, API, внешний источник, Docker, CI/CD | `RagWebsite/`, `docker/`, `.github/` | этот README, [docs/CI.md](docs/CI.md) |
| 4 | Интеграционные тесты, метрики, комбинации «поиск × LLM» | `tests/integration`, `eval/` | [eval/README.md](eval/README.md), [tests/integration/README.md](tests/integration/README.md) |

- Контракты между сервисами: [contracts/](contracts/README.md).
- Работаем в своих ветках → Pull Request в `main` → после мержа CI сам прогонит тесты и метрики
  и покажет отчёт «стало лучше или хуже» ([docs/CI.md](docs/CI.md)).
- Стало лучше или хуже — одной командой: `python eval/run_eval.py` (стек должен быть поднят).
  Метрики считаются по этапам: `retrieval` (участник 1), `generation` (участник 2), `e2e` (участник 4);
  свои метрики каждый пишет в `eval/suites/<свой этап>/` — [eval/README.md](eval/README.md).

---

## Содержание

1. [Быстрый старт в Docker (5 минут)](#1-быстрый-старт-в-docker-5-минут)
2. [Подключить LLM](#2-подключить-llm)
3. [Свои документы и смена датасета (Dataset A → B)](#3-свои-документы-и-смена-датасета-dataset-a--b)
4. [API для тестов: как дёргать сервис](#4-api-для-тестов-как-дёргать-сервис)
5. [Проверка сценариев контракта (сбой Википедии и т.п.)](#5-проверка-сценариев-контракта)
6. [Все настройки (.env)](#6-все-настройки-env)
7. [Запуск без Docker (для разработки)](#7-запуск-без-docker-для-разработки)
8. [Как это устроено](#8-как-это-устроено)
9. [Если что-то не работает](#9-если-что-то-не-работает)

---

## 1. Быстрый старт в Docker (5 минут)

### Шаг 0. Поставьте Docker

- **Windows / macOS:** установите [Docker Desktop](https://www.docker.com/products/docker-desktop/) и **запустите его**
  (иконка кита в трее должна перестать «крутиться»).
- **Linux:** установите Docker Engine и плагин compose (`docker compose version` должен что-то показать).

Проверка — в терминале (PowerShell, cmd, bash — неважно):

```powershell
docker compose version
```

Если видите версию (`Docker Compose version v2.x`) — всё хорошо. Если ошибку — Docker не запущен.

### Шаг 1. Скачайте репозиторий

```powershell
git clone <адрес-репозитория>
```

```powershell
cd mipt_case_4_team_25
```

Все дальнейшие команды выполняются **из этой папки** (корня репозитория, где лежит `docker-compose.yml`).

### Шаг 2. Создайте файл настроек `.env`

Windows (PowerShell или cmd):

```powershell
copy .env.example .env
```

Linux / macOS:

```bash
cp .env.example .env
```

Пока можно ничего в нём не менять — сервис запустится без LLM (режим «только поиск»).
Как подключить LLM — в [разделе 2](#2-подключить-llm).

### Шаг 3. Положите документы

Скопируйте `.docx`-файлы в папку **`data/documents`** в корне репозитория.

- Имя файла без `.docx` становится `doc_id` (например, `A-HR-001.docx` → `A-HR-001`).
- Подпапки тоже читаются.
- Нет своих документов? Для пробы скопируйте демо-набор из `data/demo` (3 вымышленных регламента):

  ```powershell
  copy data\demo\*.docx data\documents\
  ```

  (Linux/macOS: `cp data/demo/*.docx data/documents/`)

### Шаг 4. Запустите

```powershell
docker compose up -d --build
```

Первая сборка занимает 2–5 минут (скачиваются образы .NET и Node). Следующие запуски — секунды.

### Шаг 5. Проверьте

- Откройте **http://localhost:8000** — фронтенд.
- Откройте **http://localhost:8000/docs** — Swagger со всеми методами.
- Или в терминале:

  ```powershell
  curl http://localhost:8000/health
  ```

  Должно вернуть что-то вроде `{"status":"ok","index_ready":true,"documents_indexed":3,...}`.

При первом старте сервис **сам** проиндексирует `data/documents` (если индекса ещё нет).
Если `index_ready` = `false` — подождите несколько секунд или нажмите «Переиндексировать»
на вкладке «Индекс» (или вызовите `POST /index`, см. [раздел 4](#4-api-для-тестов-как-дёргать-сервис)).

### Полезные команды

| Что сделать | Команда |
|---|---|
| Посмотреть логи | `docker compose logs -f` (все сервисы) или `docker compose logs -f retrieval` (выход — Ctrl+C) |
| Остановить | `docker compose down` |
| Перезапустить после правки `.env` | `docker compose up -d` |
| Пересобрать после изменения кода (`git pull`) | `docker compose up -d --build` |
| Удалить сохранённый индекс | `docker compose down` → `docker volume rm rag-retrieval-index` |
| Статус контейнера | `docker compose ps` (колонка STATUS: `healthy` — всё ок) |

---

## 2. Подключить LLM

Генерация ответа идёт через **любой OpenAI-совместимый API**. Нужны три переменные в `.env`:

```ini
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=sk-...
LLM_MODEL=gpt-4o-mini
```

После правки `.env` выполните `docker compose up -d` (контейнер пересоздастся с новыми настройками).
В `GET /health` поле `llm_configured` станет `true`.

Варианты `LLM_BASE_URL`:

| Где LLM | `LLM_BASE_URL` | Ключ |
|---|---|---|
| OpenAI | `https://api.openai.com/v1` | нужен |
| OpenRouter | `https://openrouter.ai/api/v1` (модели вида `openai/gpt-4o-mini`) | нужен |
| Шлюз организатора / любой OpenAI-совместимый | адрес шлюза, обычно заканчивается на `/v1` | по правилам шлюза |
| Ollama на вашем компьютере (не в Docker) | `http://host.docker.internal:11434/v1` | не нужен (оставьте пустым) |
| Ollama из нашего compose (см. ниже) | `http://ollama:11434/v1` | не нужен |

> ⚠️ Ключи пишутся **только** в `.env`. Файл `.env` в git не попадает (он в `.gitignore`) — не коммитьте ключи.

### Без облака: Ollama в Docker (необязательно)

```powershell
docker compose --profile ollama up -d --build
```

Поднимется контейнер Ollama и один раз скачает модель `qwen2.5:3b` (~2 ГБ).
Следить за скачиванием: `docker compose logs -f ollama-pull`. В `.env`:

```ini
LLM_BASE_URL=http://ollama:11434/v1
LLM_API_KEY=
LLM_MODEL=qwen2.5:3b
```

затем `docker compose --profile ollama up -d`.
На CPU маленькая модель отвечает 10–40 секунд; если не укладывается в лимит 60 с — используйте облачный API.

### Семантический поиск

Семантический поиск (E5) — зона участника 1, он живёт в retrieval-сервисе: как включить, написано
в [services/retrieval/README.md](services/retrieval/README.md). Методы, которые сервис умеет, видны
в `GET /health` → `components.retrieval.methods`, выбрать метод на запрос — поле `retriever` в `/ask`.

---

## 3. Свои документы и смена датасета (Dataset A → B)

Код и промпты при смене датасета не меняются — только путь к папке. Три способа:

**Способ 1 — положить файлы в `data/documents`** и переиндексировать:
во фронтенде кнопка «Переиндексировать» или `POST /index` без тела.

**Способ 2 — указать другую папку компьютера** в `.env`:

```ini
DOCS_PATH=D:/datasets/Dataset_B_CLOSED/documents
```

затем `docker compose up -d` и `POST /index`.
(Путь — на вашем компьютере; внутри контейнера эта папка всегда видна как `/data/documents`.)

**Способ 3 — без перезапуска, если датасет лежит внутри `data/` репозитория.**
Вся папка `data/` подключена в контейнер как `/data/host`. Например, для `data/Dataset_B/documents`:

```json
POST /index
{"data_dir": "/data/host/Dataset_B/documents"}
```

Ответ `POST /index` содержит `documents_indexed`, `chunks_indexed`, `elapsed_sec` и **`issues` — отчёт об ошибках
в документах** (битые файлы, пустые документы, неподдерживаемые форматы, повторяющиеся `doc_id`).
Отчёт последней индексации виден на вкладке «Индекс» и в `GET /api/index/issues`.

---

## 4. API для тестов: как дёргать сервис

Базовый адрес: `http://localhost:8000`. Интерактивно — Swagger: **http://localhost:8000/docs**.
Все поля JSON — в `snake_case`.

| Метод | Путь | Что делает |
|---|---|---|
| `GET` | `/health` | Готовность: `index_ready`, `documents_indexed`, `external_enabled` (+ доп. поля) |
| `POST` | `/index` | Полная переиндексация. Тело необязательно: `{"data_dir": "..."}` |
| `POST` | `/ask` | Вопрос → ответ с источниками |
| `POST` | `/search` | *Доп.:* только поиск без LLM — быстро считать HitRate@k / Recall@k |
| `GET` | `/api/index/issues` | *Доп.:* отчёт о проблемных файлах последней индексации |
| `GET` | `/openapi/v1.json` | OpenAPI-схема (для генерации клиентов) |

### `POST /ask`

Запрос:

```json
{
  "question": "Сколько дней длится ежегодный отпуск?",
  "mode": "local_only",
  "top_k": 5
}
```

- `mode`: `local_only` (по умолчанию) — только документы; `local_plus_external` — документы + Википедия.
- `top_k`: сколько кандидатов вернуть в `retrieved` (по умолчанию 5; возвращается не меньше 5).
- *Необязательно:* `retriever` — метод поиска retrieval-сервиса (`bm25` — baseline, `semantic`, …;
  список — `GET /health` → `components.retrieval.methods`); `llm_model` — другая LLM на этот запрос;
  `no_cache`: `true` — не брать ответ из кэша.

Ответ (сокращённо):

```json
{
  "status": "answered",
  "answer": "Ежегодный отпуск — 28 календарных дней [1].",
  "sources": [
    {"doc_id": "DEMO-HR-001", "source_type": "local", "excerpt": "…28 календарных дней.", "url": null, "title": "Регламент…"}
  ],
  "retrieved": [
    {"doc_id": "DEMO-HR-001", "source_type": "local", "rank": 1, "score": 4.47, "excerpt": "…", "url": null, "title": "…"}
  ],
  "external_source": {"used": false, "status": "disabled", "message": "mode=local_only"},
  "error_message": null,
  "retriever": "bm25",
  "generator": "openai/gpt-4.1-mini",
  "latency_ms": 850,
  "cached": false
}
```

- `status`: `answered` | `insufficient_evidence` (в источниках нет ответа) | `error` (технический сбой: LLM или
  сервис команды не ответил; текст в `error_message`, `retrieved` при этом сохраняется, если поиск отработал).
- `sources` — только те документы, на которые ответ реально ссылается; `[n]` в `answer` = `sources[n-1]`.
- `retrieved` — **всегда** заполнен (даже при отказе): лучший фрагмент каждого документа, `doc_id` уникальны.
  Внешние статьи идут после локальных с `source_type: "external"`, `doc_id` = название статьи, `url` = ссылка.
- `score` — оценка выбранного метода поиска (для `bm25` — BM25, для `semantic` — косинус).
- `external_source.status`: `ok` | `disabled` | `unavailable` | `timeout` | `error`.

### Примеры вызова

**Python** (удобнее всего для скриптов оценки):

```python
import requests

BASE = "http://localhost:8000"
print(requests.get(f"{BASE}/health").json())
print(requests.post(f"{BASE}/index", json={}).json())          # переиндексация из DATA_DIR

r = requests.post(f"{BASE}/ask", json={
    "question": "Сколько дней длится ежегодный отпуск?",
    "mode": "local_only",
    "top_k": 5,
}, timeout=90).json()
print(r["status"], r["answer"])
print([x["doc_id"] for x in r["retrieved"]])                    # для HitRate@5 / Recall@5

# Baseline vs итоговое решение — тот же вопрос с разным поиском (без LLM, быстро):
for kind in ("bm25", "semantic"):
    s = requests.post(f"{BASE}/search", json={"question": "...", "top_k": 5, "retriever": kind}).json()
    print(kind, [x["doc_id"] for x in s["retrieved"]])
```

**curl** (Linux / macOS / WSL):

```bash
curl http://localhost:8000/health
curl -X POST http://localhost:8000/index
curl -X POST http://localhost:8000/ask -H "Content-Type: application/json" \
     -d '{"question": "Сколько дней длится ежегодный отпуск?", "mode": "local_only", "top_k": 5}'
```

**PowerShell** (Windows). Тело отправляем байтами UTF-8, иначе кириллица испортится:

```powershell
$body = @{ question = "Сколько дней длится ежегодный отпуск?"; mode = "local_only"; top_k = 5 } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://localhost:8000/ask -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($body))
```

> На Windows `curl` с русским текстом прямо в команде часто ломает кодировку (сервер ответит
> `400 Некорректный запрос`). Используйте Python/PowerShell, как выше, или положите JSON в файл (в UTF-8)
> и отправьте `curl -X POST ... --data-binary "@question.json"`.

В папке сервера есть файл [`RagWebsite.Server.http`](RagWebsite/RagWebsite.Server/RagWebsite.Server.http) —
готовые запросы для VS Code (REST Client) / Rider / Visual Studio.

---

## 5. Проверка сценариев контракта

Эти проверки эксперт делает на финальной приёмке — их можно воспроизвести заранее.

**Внешний источник выключен.** В `.env`: `EXTERNAL_ENABLED=false` → `docker compose up -d`.
Запрос с `"mode": "local_plus_external"` вернёт HTTP 200, локальный ответ и `external_source.status = "disabled"`.

**Внешний источник недоступен.** В `.env`: `EXTERNAL_BASE_URL=http://127.0.0.1:1` → `docker compose up -d`.
HTTP 200, локальный ответ, `external_source.status = "unavailable"` (при зависании — `"timeout"` не дольше
`EXTERNAL_TIMEOUT_SEC`).

**Чистый индекс + новый корпус.** `docker compose down` → `docker volume rm rag-retrieval-index` → задать `DOCS_PATH`
→ `docker compose up -d` → `POST /index` → проверить `documents_indexed`.

**Повторяемость.** Модель вызывается с `temperature = 0`, а одинаковые вопросы к одному индексу кэшируются
в памяти процесса (поле `cached: true`), поэтому повторные прогоны дают тот же ответ.
Для честного повторного вызова LLM передайте `"no_cache": true`.

Не забудьте вернуть `EXTERNAL_ENABLED=true` и `EXTERNAL_BASE_URL=https://ru.wikipedia.org/w/api.php`.

---

## 6. Все настройки (`.env`)

Шаблон с комментариями — [`.env.example`](.env.example). Уже заданные переменные окружения
важнее значений из `.env`.

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `DATA_DIR` | `./data/documents` | Папка с `.docx` (читает retrieval). **В Docker не трогать** (там всегда `/data/documents`, папку задаёт `DOCS_PATH`) |
| `INDEX_DIR` | `./data/index-retrieval` | Куда retrieval сохраняет индекс. В Docker — том `rag-retrieval-index` |
| `EXTERNAL_ENABLED` | `true` | Включить Википедию (gateway) |
| `EXTERNAL_BASE_URL` | `https://ru.wikipedia.org/w/api.php` | MediaWiki API |
| `EXTERNAL_TIMEOUT_SEC` | `4` | Таймаут Википедии, с (максимум 5) |
| `PORT` | `8000` | Порт gateway (API + фронтенд + Swagger) |
| `LLM_BASE_URL` | — | OpenAI-совместимый API (читает generation). Пусто — режим без LLM |
| `LLM_API_KEY` | — | Ключ LLM |
| `LLM_MODEL` | — | Модель |
| `LLM_SEED` | `42` | seed в запросах к LLM для повторяемости ответов (у OpenAI — «по возможности»); `off` — не передавать |
| `MODELS_DIR` | `./models` | Каталог локальных весов (retrieval, например E5) |
| `DOCS_PATH` | `./data/documents` | *Только Docker:* папка на компьютере, подключаемая как `/data/documents` |
| `RETRIEVAL_WITH_TORCH` | `1` | при сборке retrieval-образа запечь модель E5. `0` — сборка быстрее, но тогда ставьте `SEMANTIC_ENABLED=false` (останется только BM25), иначе модель будет качаться при старте |
| `GENERATION_ENGINE` | `alexr` | Реализация generation. Она одна — `alexr` (сервис AlexR); переменная оставлена как точка расширения |
| `RETRIEVAL_URL` / `GENERATION_URL` | `http://localhost:8001` / `:8002` | Адреса сервисов для gateway без Docker (в compose заданы сами) |

Тонкие параметры gateway (менять только осознанно и до freeze): `CONTEXT_CHUNKS` (6 фрагментов в контексте LLM),
`EXTERNAL_MAX_RESULTS` (2 статьи), `ANSWER_CACHE` (`true`), таймауты сервисов `RETRIEVAL_TIMEOUT_SEC` (10),
`RETRIEVAL_INDEX_TIMEOUT_SEC` (290), `GENERATION_TIMEOUT_SEC` (50). Параметры поиска и LLM — в README сервисов.

---

## 7. Запуск без Docker (для разработки)

Нужны [.NET SDK 10](https://dotnet.microsoft.com/download) и [Node.js 22+](https://nodejs.org/).

**Python-сервисы** — retrieval и generation, см. README в `services/retrieval` и `services/generation`
(там `uvicorn … --port 8001/8002`). Без них gateway не ответит на `/ask`.

**Gateway** (читает `.env` из корня репозитория; сервисы ищет на `localhost:8001` и `localhost:8002`):

```powershell
cd RagWebsite/RagWebsite.Server
dotnet run
```

API и Swagger — на `http://localhost:8000` (порт из `PORT`).

**Фронтенд в режиме разработки** (горячая перезагрузка; запросы к API проксируются на `localhost:8000`):

```powershell
cd RagWebsite/ragwebsite.client
npm install
npm run dev
```

Откройте `http://localhost:5173`.

Решение `Rag.slnx` открывается в Visual Studio / Rider (сервер + клиентский проект).

Демо-документы можно перегенерировать: `python scripts/make_demo_docs.py` (без сторонних библиотек).

---

## 8. Как это устроено

```
                 ┌──────────── gateway :8000 (.NET) ────────────┐
 клиент ────────►│ /health /index /ask, фронтенд, Википедия, кэш│
                 └───┬──────────────────────────────────┬───────┘
     POST /search    │                                  │  POST /generate
     POST /index     ▼                                  ▼
          retrieval :8001 (Python)            generation :8002 (Python)
          .docx → фрагменты → индекс          фрагменты → LLM → ответ [n]
          → поиск (bm25 | semantic …)         «НЕДОСТАТОЧНО_ДАННЫХ» → отказ
```

Путь вопроса: gateway параллельно ищет в retrieval-сервисе и (в режиме `local_plus_external`) в Википедии,
складывает лучшие фрагменты в контекст, отдаёт его в generation-сервис, а из ответа собирает `sources`:
только процитированные документы, ссылки `[n]` перенумерованы под `sources`.

- **Внешний источник** — реализация интерфейса `IExternalSource` (`WikipediaSource`) в gateway; любой сбой
  превращается в статус, а не в исключение. В Википедию уходят только ключевые слова вопроса — локальные
  документы не передаются.
- **Сбой сервиса команды** — `/ask` отвечает `status: "error"` с причиной в `error_message` (HTTP 200,
  найденные фрагменты в `retrieved` сохраняются); `/health` показывает состояние в `components`.
- **Без LLM** — generation работает в «экстрактивном» режиме: ответ = самый релевантный фрагмент.
- **Кто ответил** — в каждом ответе `/ask`: `retriever` (метод поиска) и `generator` (модель LLM или `extractive`).

### Структура репозитория

```
Rag.slnx                         решение (gateway + клиент)
.github/workflows/               CI (после мержа в main) и CD (пока только вручную) — docs/CI.md
contracts/                       контракты между gateway и сервисами
services/
  retrieval/                     участник 1: FastAPI, движок поиска, тесты, Dockerfile
  generation/                    участник 2: FastAPI, LLM, промпты, тесты, Dockerfile
eval/                            run_eval.py — метрики против baseline, compare.py — сводная таблица вариантов; suites/, datasets/, baselines/
tests/integration/               интеграционные тесты против запущенного стека (каркас, участник 4)
docs/CI.md                       как устроены пайплайны
VERSION, CHANGELOG.md            номер версии и история изменений
.env.example                     шаблон настроек (скопировать в .env)
docker-compose.yml               запуск всего одной командой
docker/
  Dockerfile                     образ gateway: сборка клиента → сборка сервера → итоговый aspnet-образ
  build-image.ps1                собрать образы всех сервисов в .tar (перенос на другой сервер)
data/
  documents/                     сюда кладутся .docx (в git не попадают)
  demo/                          3 демо-документа
scripts/make_demo_docs.py        генератор демо-документов
RagWebsite/
  RagWebsite.Server/             ASP.NET Core API (gateway)
    Controllers/                 Health, Index, Ask(+Search)
    Models/                      модели API (контракт)
    Services/
      External/                  IExternalSource, WikipediaSource, KeywordQueryBuilder
      Remote/                    клиенты retrieval- и generation-сервисов
      Indexing/                  IndexingService (POST /index → retrieval)
      RagService.cs              конвейер /ask
      AnswerAssembler.cs         sources и перенумерация ссылок [n]
    RagOptions.cs, DotEnv.cs     настройки из переменных окружения / .env
  ragwebsite.client/             React + Vite + Chakra UI
```

---

## 9. Если что-то не работает

| Симптом | Что сделать |
|---|---|
| `docker: command not found` / `error during connect` | Docker не установлен или не запущен. Запустите Docker Desktop и подождите. |
| `port is already allocated` | Порт 8000 занят. В `.env` поставьте `PORT=8080` → `docker compose up -d` → открывайте `http://localhost:8080`. |
| `index_ready: false`, `documents_indexed: 0` | В `data/documents` нет `.docx` или `DOCS_PATH` указывает не туда. Положите файлы и вызовите `POST /index`. |
| `POST /index` → `Папка с документами не найдена` | Путь `data_dir` должен быть путём **внутри контейнера** (`/data/documents` или `/data/host/...`), а не `D:\...`. |
| `status: "error"`, `LLM API: HTTP 401` | Неверный `LLM_API_KEY`. |
| `status: "error"`, `LLM недоступна` / `не ответила за 45 с` | Проверьте `LLM_BASE_URL` (обычно заканчивается на `/v1`), доступность сервера LLM, для Ollama — что модель скачана. |
| Ответ начинается с `[Режим без LLM…]` | LLM не настроена (`LLM_BASE_URL` пуст) — это нормально для тестов поиска. |
| Википедия всегда `unavailable` | Нет интернета в контейнере / прокси. Локальная часть при этом работает. |
| `400 Некорректный запрос` с кириллицей | Кодировка тела не UTF-8 — см. примеры в [разделе 4](#4-api-для-тестов-как-дёргать-сервис). |
| Изменил `.env`, а ничего не поменялось | Нужно `docker compose up -d --force-recreate` (контейнеры пересоздаются). |
| В отчёте `issues` есть ошибки | Это файлы, которые не удалось прочитать (битые, не .docx). Остальные проиндексированы. |
| `status: "error"`, `retrieval-сервис недоступен` / `generation-сервис …` | Сервис команды не отвечает. `docker compose ps` и `docker compose logs retrieval` (или `generation`). |
| `docker compose up` долго собирает retrieval | torch и модель E5 весят много, первая сборка 5–10 минут. Быстрее: `RETRIEVAL_WITH_TORCH=0` и `SEMANTIC_ENABLED=false` в `.env` (только BM25). |

---

Версия — в файле [`VERSION`](VERSION), история — в [`CHANGELOG.md`](CHANGELOG.md); `GET /api/version` и шапка фронтенда
показывают запущенную версию.
