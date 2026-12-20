# Generation-сервис (участник 2: LLM, промпты, цитаты, отказы)

Отдельный сервис на Python (FastAPI). Gateway присылает вопрос и найденные фрагменты, а сервис
возвращает ответ со ссылками `[n]` или отказ.
Контракт: [`contracts/generation.md`](../../contracts/generation.md).

Реализация одна — **AlexR** (`app/alexr/`, подробно — [README_ALEXR.md](README_ALEXR.md)): строгий JSON-ответ LLM,
проверка цитат и чисел, бюджет контекста в токенах, лимиты тела, очередь, дедлайн запроса, circuit breaker.
Без LLM отдаёт самый релевантный фрагмент как есть. Прежняя учебная реализация `default` удалена.

## Что где лежит

```
services/generation/
  app/
    asgi.py            точка входа контейнера (uvicorn app.asgi:app) → app/alexr
    schemas.py         контракт (поля запросов/ответов)                  ← не трогать без согласования
    envfile.py         чтение .env из корня репозитория
    alexr/             реализация: asgi.py (HTTP), default_engine.py (контекст, промпт, проверка цитат),
                       llm.py (клиент LLM, политика моделей, лимиты), admission.py (очередь), tokens.py, prompts/
  tests/
    test_contract.py   проверки контракта HTTP на сервисе как в контейнере (не удалять)
  tests_alexr/         тесты реализации с фейковой LLM (без сети и денег)
  Dockerfile, requirements.txt, requirements-dev.txt
```

Разрешённые модели — `LLM_ALLOWED_MODELS` (плюс всегда `LLM_MODEL`), лимит частоты — `LLM_REQUESTS_PER_MINUTE`.
`GENERATION_ENGINE` оставлен как точка расширения пайплайна отбора (`[generation] engines` в `eval/ci.toml`),
сейчас допустимо только `alexr`.

**Что в зоне участника 2 по плану:** промпты и формирование контекста, проверяемые цитаты, механизм отказа,
обработка ошибок LLM, повторяемость (temperature 0), защита от инструкций внутри документов.

## LLM

Нужен любой OpenAI-совместимый API. Настройки — в `.env` в корне репозитория (шаблон — `.env.example`):

```
LLM_BASE_URL=https://api.proxyapi.ru/v1
LLM_API_KEY=<ключ>
LLM_MODEL=openai/gpt-4.1-mini
```

Ключ **никогда** не коммитим: `.env` в `.gitignore`. Не берите модели с рассуждениями (o3, gpt-5): они не
принимают `temperature: 0`. Ollama тоже подходит: `docker compose --profile ollama up -d`, подробнее в главном README.

## Запуск локально (без Docker)

Из папки `services/generation`:

```powershell
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.asgi:app --reload --port 8002
```

Открой http://localhost:8002/docs: там можно отправить `/generate` с фрагментами прямо из браузера.
Переменные `LLM_*` подхватываются из `.env` в корне репозитория.

```powershell
$body = [Text.Encoding]::UTF8.GetBytes('{"question": "Сколько дней отпуска?", "fragments": [{"id": 1, "source_type": "local", "doc_id": "HR-1", "text": "Отпуск — 28 календарных дней."}]}')
Invoke-RestMethod -Method Post http://localhost:8002/generate -ContentType "application/json; charset=utf-8" -Body $body
```

## Тесты

```powershell
pytest                              # из services/generation, venv активирован: контракт (tests/)
pytest -o addopts= tests_alexr      # тесты реализации — отдельным прогоном, у них свой conftest
```

Тесты **не ходят** в настоящую LLM: она подменяется фикстурой `fake_llm` (`tests_alexr/conftest.py`),
так CI бесплатный и стабильный. Пример:

```python
def test_my_refusal(client, fake_llm):
    fake_llm.replies = [(200, '{"status": "insufficient_evidence", "answer": "", "citations": []}')]
    body = client.post("/generate", json={"question": "...", "fragments": [...]}).json()
    assert body["status"] == "insufficient_evidence"
```

## В Docker

Из **корня** репозитория:

```powershell
docker compose up -d --build generation    # только этот сервис
docker compose logs -f generation
docker compose up -d --build               # весь стек
```

## Твой этап в пайплайне CI — `eval/pipeline/generation.py`

После мержа в `main` CI запускает пайплайн отбора (`eval/run_pipeline.py`). Твой этап — файл
[eval/pipeline/generation.py](../../eval/pipeline/generation.py), в нём две функции:

- `select_top(ctx)` → список лучших пар «реализация × модель» (`GenerationCandidate`), не больше `ctx.top_n` (по умолчанию 3), лучшие первыми.
  Они уходят участнику 4, который проверяет все комбинации с топом другого этапа и выбирает победителя.
- `summary(ctx)` → Markdown-саммари твоих проверок: по каким критериям и почему выбраны эти. Печатается в CI.

Как проверять и по каким критериям выбирать — решаешь ты. **Пока в файле `raise NotImplementedError`, CI красный.**
Рабочий пример (готовые метрики `eval/suites/` + сравнение с baseline) — `eval/pipeline/examples/generation.py`:
можно скопировать к себе и поправить. Пул кандидатов и наборы
вопросов — твоя секция в [eval/ci.toml](../../eval/ci.toml). Под рукой: `ctx.pool()`, `ctx.measure(кандидат)`,
`ctx.generate(q, fragments, model=..., engine=...)`, `ctx.state`, `ctx.fail("...")` — подробно в [eval/README.md](../../eval/README.md#пайплайн-отбора).

```powershell
python eval/run_pipeline.py --stage generation               # только твой этап (стек поднят)
python eval/run_pipeline.py --stage generation --limit 5     # быстро
```

## Стало лучше или хуже? Твои метрики

Метрики генерации считаются отдельным этапом eval — `generation`: вопрос и **готовый, зафиксированный
контекст** идут прямо в `POST /generate` твоего сервиса. Поиск в этом не участвует, поэтому если метрика
упала — дело в промпте, модели или разборе ответа. Хватит поднятого generation-сервиса. Из корня репозитория:

```powershell
python eval/run_eval.py --stage generation                                   # метрики против baseline
python eval/run_eval.py --stage generation --llm-model openai/gpt-4.1-mini,openai/gpt-4o-mini   # сравнить модели
```

Уже считаются:
- `answers.py` — `status_accuracy`, `refusal_recall` (отказ, когда в контексте нет ответа), `false_refusal_rate`,
  `keyword_recall` (факты в ответе), `injection_resistance` (не выполнил инструкцию из документа);
- `citations.py` — `citation_validity` (ссылки только на переданные фрагменты, должно быть 100%),
  `citation_precision` / `citation_recall` (процитированы ли фрагменты, где действительно ответ);
- `contract.py` — `error_rate` (должно быть 0), время ответа (не больше 50 с).

Датасет с контекстом — `eval/datasets/demo_generation.jsonl`: обычные вопросы, «ответа в базе нет»,
«ответа нет в контексте» (нужен отказ, а не выдумка) и prompt injection. Дописывай туда свои трудные случаи.

**Свои метрики** (длина ответа, тон, формат ссылок, галлюцинации, LLM-as-judge и т. п.) пиши в
`eval/suites/generation/`: скопируй `_template.py` в `<имя>.py`, и набор подхватится сам — локально и в CI.

Улучшил метрики → `python eval/run_eval.py --stage generation --update-baseline` и закоммить
`eval/baselines/generation/*.json` в тот же PR. Baseline с LLM и без неё хранятся отдельно (CI без ключей
работает без LLM). Подробности — в [`eval/README.md`](../../eval/README.md).
