# История версий

Номер текущей версии — в файле `VERSION`. Нумерация `МАЖОРНАЯ.МИНОРНАЯ.ПАТЧ`.
Новые релизы дописываются сверху. Выпуск версии: поменять `VERSION` → дописать раздел сюда → commit + tag.

## 0.4.0 — 2026-12-19

CI выбирает лучшую комбинацию RAG: пайплайн отбора, у каждого этапа свой владелец.

### Пайплайн отбора (`eval/run_pipeline.py`, `eval/pipeline/`)
- Этап 1 — `pipeline/retrieval.py` (участник 1): `select_top()` → топ методов поиска, `summary()`.
- Этап 2 — `pipeline/generation.py` (участник 2): `select_top()` → топ пар «реализация × модель», `summary()`.
- Этап 3 — `pipeline/combos.py` (участник 4): `evaluate()` для каждой комбинации топов (подаются
  автоматически), `pick_winner()` → победитель, `summary()`.
- Каркас `pipeline/kit.py`: кандидаты, контекст этапа (`ctx.measure` — готовые метрики с baseline,
  запросы к сервисам, переключение реализации generation, `ctx.pytest` на комбинации, `ctx.fail`).
- Файлы этапов — заготовки с `raise NotImplementedError`: **пока этап не заполнен владельцем, CI красный**.
  Незаполненный этап 1 или 2 не блокирует этап 3 — он идёт на всём пуле. Рабочие примеры всех этапов —
  `pipeline/examples/` (локально: `run_pipeline.py --examples`).
- Настройки — `eval/ci.toml`: размер топа, корпус, пулы кандидатов и наборы вопросов по этапам.
- Отчёт — Summary запуска и артефакт: `eval/results/pipeline-report.md`, `pipeline.json`.
- `tests/integration`: `api.ask()` подставляет комбинацию из `RAG_RETRIEVER` / `RAG_LLM_MODEL`.

### Retrieval-сервис
- Удалена встроенная заглушка `simple` (и `RETRIEVAL_ENGINE`): в сервисе только движок участника 1.
  `RETRIEVAL_WITH_TORCH` по умолчанию `1` — модель E5 запекается в образ.
- Сторож `tests/test_unit_tests_required.py`: pytest сервиса красный, пока у движка нет своих юнит-тестов
  (минимум 5, в `tests_team/`). Контрактные тесты идут на движке участника 1 с `SEMANTIC_ENABLED=false`.
- Из baseline убраны варианты с заглушкой.

### CI
- Интеграция и пайплайн идут, даже если упал pytest сервиса: CI красный, но результаты этапов видны.
- Вместо прогона всех вариантов против baseline — пайплайн отбора. Переменные `EVAL_LLM_MODELS`,
  `EVAL_GENERATION_ENGINES`, `EVAL_RETRIEVERS` больше не читаются: пулы — в `eval/ci.toml`.
- `LLM_BASE_URL` и `LLM_MODEL` читаются из Variables, а не из Secrets: значения секретов GitHub заменяет
  на `***`, и имя модели в отчётах было не видно. Секретом остаётся только `LLM_API_KEY`.

## 0.3.0 — 2026-12-19

Наработки команды в `main` и CI, который сравнивает все варианты, а не по одному на этап.

### Команда
- Участник 1: движок поиска `team` — BM25 и E5 ONNX INT8 (`services/retrieval`).
- Участник 2: защищённый сервис generation AlexR (`services/generation/app/alexr`, тесты `tests_alexr`).
- Участник 4: интеграционные тесты по контракту, `demo_hard`, Dataset A (`dev_A`, `test_A`), `eval/analyze.py`.

### Generation
- `GENERATION_ENGINE=alexr` запускает сервис AlexR: контейнер стартует `app.asgi:app`, который выбирает
  реализацию (`default` — код команды, `alexr` — AlexR). Контракт `/health` и `/generate` общий.

### Eval
- Метка варианта и ключ baseline собираются из `/health`: движок, метод поиска, модель
  (`retrieval=team,generation=alexr,retriever=semantic,llm=…`). Вариант больше не сравнивается с чужим baseline.
  Ключи существующих baseline переведены в новый формат.
- `--retriever all` — все методы, которые отдаёт retrieval-сервис.
- `eval/compare.py` — сводная таблица вариантов между собой (лучшее значение в столбце — жирным).
- Baseline для движка `team` и обеих реализаций generation, с LLM и без.

### CI
- Integration по умолчанию на движке поиска `team` с моделью E5.
- Eval гоняет все варианты: retrieval — каждый метод; generation и e2e — каждая реализация generation
  × метод поиска × модель (`EVAL_LLM_MODELS`). В Summary — сводная таблица и подробные отчёты.
- Тесты `tests_*` сервисов (например, `tests_alexr`) запускаются отдельно от основных.
- Временно: в `test_index_other_folder_switches_corpus` проверка порядка на корпусе из 2 документов — предупреждение
  (`KnownIssueWarning`, аннотация в CI) вместо падения, пока не исправлен IDF у BM25 движка `team`.

## 0.2.0 — 2026-12-17

Разделение на микросервисы по зонам ответственности команды, CI/CD и проверка качества.

### Архитектура
- `services/retrieval` (участник 1) и `services/generation` (участник 2) — Python/FastAPI-сервисы с каркасом:
  HTTP и контракт готовы, свой код подключается через класс движка (`RETRIEVAL_ENGINE`, `GENERATION_ENGINE`).
  Готовый адаптер под модули ветки `Zmeypython`.
- Gateway (.NET) стал оркестратором: поиск и генерация — в сервисах (`RETRIEVAL_URL`, `GENERATION_URL`),
  в gateway остались API по контракту, Википедия, сборка `sources` и кэш. Встроенные чтение DOCX, индекс,
  BM25, эмбеддинги и LLM-клиент из gateway удалены, как и `/api/documents`.
- Сбой сервиса команды → `/ask` отвечает `status: "error"` с причиной; `/health` → `components`.
- `POST /index` проксируется в retrieval-сервис.
- `/ask`: необязательный `llm_model` — подменить LLM на один запрос (матрица «поиск × LLM»).
- Контракты между сервисами — `contracts/`.

### Качество и тесты
- `eval/run_eval.py` — метрики по этапам конвейера против baseline, у каждого этапа свои наборы
  (`eval/suites/<этап>/`) и baseline (`eval/baselines/<этап>/`):
  - `retrieval` (участник 1) — прямо через `/search`: HitRate@1/3/5/10, Recall@5/10, MRR, nDCG@5, время поиска и индексации;
  - `generation` (участник 2) — `/generate` на зафиксированном контексте (`demo_generation.jsonl`): статусы, отказы,
    факты, устойчивость к prompt injection, валидность/точность/полнота цитат, время;
  - `e2e` (участник 4) — `/ask` через gateway: HitRate@5/Recall@5, статусы, источники, факты, доказательства, контракт.
- `tests/integration` — каркас интеграционных тестов (клиент, ожидание готовности, маркеры) и гайд
  для участника 4 с обязательными проверками по контракту.
- Unit-тесты обоих сервисов (LLM в тестах подменяется фейком).

### CI/CD
- `.github/workflows/ci.yml` — после мержа в `main` (и вручную): сборка gateway и фронтенда, pytest сервисов,
  весь стек в Docker, контракт, eval с отчётом в Summary, сценарий недоступной Википедии.
- `.github/workflows/cd.yml` — пока только ручной запуск: образы трёх сервисов в GHCR.
- Образ gateway запускается не от root; `docker/build-image.ps1` собирает все три образа.

## 0.1.0 — 2026-12-16

Первый сквозной прототип бекенда.

### API (контракт проверки)
- `GET /health`, `POST /index` (синхронная полная переиндексация, необязательный `data_dir`), `POST /ask`
  (`local_only` / `local_plus_external`, `top_k`, статусы `answered` / `insufficient_evidence` / `error`).
- Настройка через переменные окружения / `.env` с именами из контракта (`DATA_DIR`, `INDEX_DIR`, `EXTERNAL_*`, `PORT`, `LLM_*`, `MODELS_DIR`).
- Дополнительно: `POST /search` (только поиск), `GET /api/documents`, `GET /api/documents/{doc_id}/chunks`,
  `GET /api/index/issues`, Swagger на `/docs`.

### Индексация
- Чтение `.docx` с заголовками и таблицами, разбиение по разделам с перекрытием.
- Отчёт об ошибках документов (битые файлы, пустые, неподдерживаемые форматы, дубли `doc_id`) в ответе
  `POST /index` и в `INDEX_DIR/index_report.json`; поддержка `manifest.jsonl`.
- Сохранение индекса на диск (атомарная запись), загрузка при старте, автоиндексация, если индекса нет.

### Поиск и ответы
- BM25 со стеммингом Snowball (baseline), семантический поиск и гибрид (RRF) через OpenAI-совместимые эмбеддинги.
- Генерация через любой OpenAI-совместимый Chat API; ссылки `[n]` на источники, отказ `НЕДОСТАТОЧНО_ДАННЫХ`,
  защита от prompt injection в документах; режим без LLM (экстрактивный).
- Кэш ответов для повторяемости, `temperature = 0`.

### Внешний источник
- Адаптер Википедии (MediaWiki API) с таймаутом ≤ 5 с; сбои → `disabled` / `unavailable` / `timeout` / `error`, локальная часть работает.

### Прочее
- Фронтенд на React + Chakra UI: вопрос/ответ с источниками и retrieved, переиндексация, отчёт об ошибках, список документов.
- Docker-образ и `docker-compose.yml` (+ необязательный профиль `ollama`).
