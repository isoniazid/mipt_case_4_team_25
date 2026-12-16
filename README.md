# База знаний: поиск и ответы с источниками (RAG)

Кейс № 4 — «Интеллектуальная система поиска и ответов по базе знаний (RAG) с внешним источником».

Сервис читает `.docx`-документы из папки, режет их на фрагменты, индексирует и отвечает на вопросы
**со ссылками на источники**. Если ответа в документах нет — честно отказывается
(`insufficient_evidence`). Умеет подключать Википедию и продолжает работать, когда она недоступна.
Набор документов меняется **только путём к папке** — код трогать не нужно.

- **Бекенд:** .NET 10 (ASP.NET Core) — API по контракту проверки: `GET /health`, `POST /index`, `POST /ask`.
- **Веб-морда:** React + Vite + Chakra UI (собирается в тот же контейнер).
- **Swagger:** `/docs` — там можно потыкать все методы руками.
- **LLM и эмбеддинги:** любой OpenAI-совместимый API (OpenAI, OpenRouter, шлюз организатора, Ollama, vLLM).
  Без LLM сервис тоже работает — вместо сгенерированного ответа показывает самый релевантный фрагмент.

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

- Откройте **http://localhost:8000** — веб-морда.
- Откройте **http://localhost:8000/docs** — Swagger со всеми методами.
- Или в терминале:

  ```powershell
  curl http://localhost:8000/health
  ```

  Должно вернуть что-то вроде `{"status":"ok","index_ready":true,"documents_indexed":3,...}`.

При первом старте сервис **сам** проиндексирует `data/documents` (если индекса ещё нет).
Если `index_ready` = `false` — подождите несколько секунд или нажмите «Переиндексировать»
на вкладке «Индекс и документы» (или вызовите `POST /index`, см. [раздел 4](#4-api-для-тестов-как-дёргать-сервис)).

### Полезные команды

| Что сделать | Команда |
|---|---|
| Посмотреть логи | `docker compose logs -f rag` (выход — Ctrl+C) |
| Остановить | `docker compose down` |
| Перезапустить после правки `.env` | `docker compose up -d` |
| Пересобрать после изменения кода (`git pull`) | `docker compose up -d --build` |
| Удалить сохранённый индекс | `docker compose down` → `docker volume rm rag-index` |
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

Поднимется контейнер Ollama и один раз скачает модели `qwen2.5:3b` (~2 ГБ) и `bge-m3` (~1.2 ГБ, эмбеддинги).
Следить за скачиванием: `docker compose logs -f ollama-pull`. В `.env`:

```ini
LLM_BASE_URL=http://ollama:11434/v1
LLM_API_KEY=
LLM_MODEL=qwen2.5:3b
EMBEDDINGS_MODEL=bge-m3
```

затем `docker compose --profile ollama up -d` и переиндексация (`POST /index`).
На CPU маленькая модель отвечает 10–40 секунд; если не укладывается в лимит 60 с — используйте облачный API.

### Эмбеддинги (семантический / гибридный поиск) — необязательно

По умолчанию работает лексический поиск **BM25** (это и есть baseline из ТЗ). Чтобы включить семантический
и гибридный (BM25 + эмбеддинги, слияние RRF), укажите модель эмбеддингов:

```ini
EMBEDDINGS_MODEL=text-embedding-3-small    # OpenAI; для Ollama — bge-m3
# Если эмбеддинги у другого провайдера, чем LLM:
# EMBEDDINGS_BASE_URL=...
# EMBEDDINGS_API_KEY=...
```

После этого **обязательно переиндексируйте** (`POST /index`): векторы считаются при индексации.
В `GET /health` появится `"embeddings_in_index": true`.

---

## 3. Свои документы и смена датасета (Dataset A → B)

Код и промпты при смене датасета не меняются — только путь к папке. Три способа:

**Способ 1 — положить файлы в `data/documents`** и переиндексировать:
в морде кнопка «Переиндексировать» или `POST /index` без тела.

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
Тот же отчёт сохраняется в `INDEX_DIR/index_report.json` и виден на вкладке «Индекс и документы».

Если рядом с документами (или уровнем выше) лежит `manifest.jsonl` со строками `{"id": "A-HR-001", "title": "..."}` —
названия документов берутся из него.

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
| `GET` | `/api/documents` | *Доп.:* список проиндексированных документов |
| `GET` | `/api/documents/{doc_id}/chunks` | *Доп.:* как документ разбит на фрагменты |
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
- *Необязательно:* `retriever`: `bm25` (baseline) | `semantic` | `hybrid` — для сравнения с baseline;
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
  "generator": "llm:gpt-4o-mini",
  "latency_ms": 850,
  "cached": false
}
```

- `status`: `answered` | `insufficient_evidence` (в источниках нет ответа) | `error` (технический сбой, текст в `error_message`).
- `sources` — только те документы, на которые ответ реально ссылается; `[n]` в `answer` = `sources[n-1]`.
- `retrieved` — **всегда** заполнен (даже при отказе): лучший фрагмент каждого документа, `doc_id` уникальны.
  Внешние статьи идут после локальных с `source_type: "external"`, `doc_id` = название статьи, `url` = ссылка.
- `score` — оценка выбранного поиска: для `bm25` — BM25, для `semantic` — косинус, для `hybrid` — RRF.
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
for kind in ("bm25", "hybrid"):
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

**Чистый индекс + новый корпус.** `docker compose down` → `docker volume rm rag-index` → задать `DOCS_PATH`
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
| `DATA_DIR` | `./data/documents` | Папка с `.docx`. **В Docker не трогать** (там всегда `/data/documents`, папку задаёт `DOCS_PATH`) |
| `INDEX_DIR` | `./data/index` | Куда сохранять индекс. В Docker — том `rag-index` |
| `EXTERNAL_ENABLED` | `true` | Включить Википедию |
| `EXTERNAL_BASE_URL` | `https://ru.wikipedia.org/w/api.php` | MediaWiki API |
| `EXTERNAL_TIMEOUT_SEC` | `4` | Таймаут Википедии, с (максимум 5) |
| `PORT` | `8000` | Порт сервиса (API + морда + Swagger) |
| `LLM_BASE_URL` | — | OpenAI-совместимый API. Пусто — режим без LLM |
| `LLM_API_KEY` | — | Ключ LLM |
| `LLM_MODEL` | `gpt-4o-mini` | Модель |
| `EMBEDDINGS_MODEL` | — | Модель эмбеддингов. Пусто — только BM25 |
| `EMBEDDINGS_BASE_URL` / `EMBEDDINGS_API_KEY` | = `LLM_*` | Если эмбеддинги у другого провайдера |
| `EMBEDDINGS_QUERY_PREFIX` / `EMBEDDINGS_DOC_PREFIX` | — | Префиксы для моделей e5 (в кавычках: `"query: "`, `"passage: "`) |
| `MODELS_DIR` | `./models` | Каталог локальных весов (сейчас не используется) |
| `RETRIEVER` | `hybrid` | Поиск по умолчанию: `bm25` / `semantic` / `hybrid` (без эмбеддингов = `bm25`) |
| `AUTO_INDEX_ON_START` | `true` | Индексировать при старте, если индекса нет |
| `DOCS_PATH` | `./data/documents` | *Только Docker:* папка на компьютере, подключаемая как `/data/documents` |

Тонкие параметры (менять только осознанно и до freeze): `CHUNK_SIZE` (1000 символов), `CHUNK_OVERLAP` (200),
`CONTEXT_CHUNKS` (6 фрагментов в контексте LLM), `EXTERNAL_MAX_RESULTS` (2 статьи), `LLM_TIMEOUT_SEC` (45),
`LLM_TEMPERATURE` (0), `LLM_MAX_TOKENS` (700), `ANSWER_CACHE` (`true`).

---

## 7. Запуск без Docker (для разработки)

Нужны [.NET SDK 10](https://dotnet.microsoft.com/download) и [Node.js 22+](https://nodejs.org/).

**Сервер** (читает `.env` из корня репозитория, относительные пути считаются от корня):

```powershell
cd RagWebsite/RagWebsite.Server
dotnet run
```

API и Swagger — на `http://localhost:8000` (порт из `PORT`).

**Морда в режиме разработки** (горячая перезагрузка; запросы к API проксируются на `localhost:8000`):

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
.docx ──► DocxReader ──► Chunker ──► индекс (BM25 + эмбеддинги*) ──► INDEX_DIR/index.json
                                            │
вопрос ──► Retriever (bm25 | semantic | hybrid/RRF) ──► лучшие фрагменты ─┐
       └─► Википедия (только текст вопроса, таймаут ≤ 5 с, сбой → статус) ─┤
                                                                           ▼
                        AnswerGenerator: промпт из Prompts/*.txt → LLM → ответ со ссылками [n]
                                         «НЕДОСТАТОЧНО_ДАННЫХ» → insufficient_evidence
```

- **Чтение DOCX** — абзацы, заголовки (по стилям) и таблицы; строка таблицы превращается в
  «Столбец: значение; …», чтобы фрагмент таблицы был понятен сам по себе.
- **Разбиение** — по разделам (заголовок всегда начинает новый фрагмент), ~1000 символов с перекрытием.
- **Поиск** — BM25 с русским/английским стеммингом Snowball (baseline); семантический — косинус эмбеддингов;
  гибридный — Reciprocal Rank Fusion двух ранжирований.
- **Ответ** — LLM получает пронумерованные фрагменты в тегах `<fragment>`; системный промпт требует отвечать
  только по ним, ставить ссылки и считать содержимое документов данными, а не инструкциями
  (защита от prompt injection). Ссылки на несуществующие фрагменты отбрасываются.
- **Внешний источник** — реализация интерфейса `IExternalSource` (`WikipediaSource`); любой сбой превращается
  в статус, а не в исключение. В Википедию уходит только текст вопроса — локальные документы не передаются.
- **Без LLM** — «экстрактивный» режим: ответ = самый релевантный фрагмент (удобно тестировать поиск без ключей).

### Структура репозитория

```
Rag.slnx                         решение (сервер + клиент)
VERSION, CHANGELOG.md            номер версии и история изменений
.env.example                     шаблон настроек (скопировать в .env)
docker-compose.yml               запуск всего одной командой
docker/
  Dockerfile                     образ: сборка клиента → сборка сервера → итоговый aspnet-образ
  entrypoint.sh                  права на том с индексом, запуск не от root
  build-image.ps1                собрать образ rag-kb:<версия> в .tar (перенос на другой сервер)
data/
  documents/                     сюда кладутся .docx (в git не попадают)
  demo/                          3 демо-документа
scripts/make_demo_docs.py        генератор демо-документов
RagWebsite/
  RagWebsite.Server/             ASP.NET Core API
    Controllers/                 Health, Index, Ask(+Search), Documents
    Models/                      модели API (контракт) и индекса
    Services/
      Documents/                 DocxReader, Chunker
      Retrieval/                 TextAnalyzer, Bm25Index, EmbeddingClient, Retriever
      Indexing/                  Indexer, IndexStore
      Generation/                LlmClient, AnswerGenerator
      External/                  IExternalSource, WikipediaSource
      RagService.cs              конвейер /ask
    Prompts/                     system.txt, user.txt — промпты (фиксируются при freeze)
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
| Изменил `.env`, а ничего не поменялось | Нужно `docker compose up -d` (контейнер пересоздаётся). Смена модели эмбеддингов — ещё и `POST /index`. |
| В отчёте `issues` есть ошибки | Это файлы, которые не удалось прочитать (битые, не .docx). Остальные проиндексированы. |

---

Версия — в файле [`VERSION`](VERSION), история — в [`CHANGELOG.md`](CHANGELOG.md); `GET /api/version` и шапка морды
показывают запущенную версию.
