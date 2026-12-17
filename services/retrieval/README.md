# Retrieval-сервис (участник 1: данные, индексация, поиск)

Отдельный сервис на Python (FastAPI). Gateway отдаёт ему индексацию и поиск, а сам собирает ответ.
Контракт (что принимать и что отдавать): [`contracts/retrieval.md`](../../contracts/retrieval.md).

Сервис **уже работает из коробки** на простом встроенном BM25 (`simple`), так что CI зелёный ещё до
того, как подключён твой код. Твоя задача — подключить свои модули вместо заглушки.

## Что где лежит

```
services/retrieval/
  app/
    main.py           HTTP: /health, /index, /search, автоиндексация при старте   ← не трогать
    schemas.py        контракт (поля запросов/ответов)                            ← не трогать без согласования
    engine.py         интерфейс движка + выбор движка (RETRIEVAL_ENGINE)         ← точка подключения
    simple_engine.py  встроенная заглушка: BM25 + Snowball
    team_engine.py    ГОТОВЫЙ адаптер под твои bm25_retriever.py / semantic_retriever.py
  configs/            твои yaml-конфиги
  tests/
    test_contract.py  проверки контракта — должны проходить для ЛЮБОГО движка (не удалять)
    test_simple_engine.py
  requirements.txt     зависимости сервиса
  requirements-dev.txt + pytest
  Dockerfile
```

Движок — это класс с двумя обязательными методами (см. `app/engine.py`):

```python
class MyEngine(RetrievalEngine):
    name = "my"
    methods = ["bm25", "semantic"]          # первый — метод по умолчанию

    def reindex(self, data_dir: Path) -> IndexStats: ...   # перестроить индекс по всем .docx
    def search(self, question: str, top_k: int, method: str) -> list[Hit]: ...
    # необязательно: save(index_dir) / load(index_dir) — сохранить и загрузить индекс
```

## Подключить свой код (ветка `Zmeypython`) — по шагам

1. Скопируй рабочие модули и конфиги:
   ```
   retrieval/bm25_retriever.py       → services/retrieval/app/bm25_retriever.py
   retrieval/semantic_retriever.py   → services/retrieval/app/semantic_retriever.py
   retrieval/configs/*.yaml          → services/retrieval/configs/
   ```
   Ноутбуки, результаты экспериментов и презентацию держи там же, где сейчас (`retrieval/`):
   в сервис они не нужны.
2. В `requirements.txt` раскомментируй блок «Движок участника 1».
3. Включи свой движок — в `.env` в корне репозитория:
   ```
   RETRIEVAL_ENGINE=team
   RETRIEVAL_WITH_TORCH=1
   ```
   Адаптер `app/team_engine.py` уже переводит твои `reindex()/search()` в интерфейс сервиса.
   Чтобы оставить только BM25 без загрузки E5, задай `SEMANTIC_ENABLED=false`.
4. В `Dockerfile` раскомментируй строку, которая скачивает E5 при сборке. Иначе модель будет
   качаться при каждом холодном старте, а у нас на него по контракту 3 минуты.
5. Прогони тесты и eval (ниже). `tests/test_contract.py` должен проходить и на твоём движке.

> ⚠️ **Важно по контракту:**
> - `POST /index` целиком — **не дольше 5 минут**. Сейчас, по твоему README, E5 на CPU индексирует 30 документов
>   примерно за 380 с. Это первое, что надо ускорить: ONNX, меньший `max_seq_length`, батчи, или BM25 синхронно,
>   а эмбеддинги в фоне.
> - Плохие файлы (битые, пустые, повторяющиеся `doc_id`) должны попадать в `issues`, а не ронять индексацию.
>   Сейчас `BM25Retriever.reindex` в таких случаях бросает исключение (в адаптере есть `TODO`).

## Запуск локально (без Docker)

Из папки `services/retrieval`:

```powershell
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
$env:DATA_DIR = "..\..\data\demo"  # bash: export DATA_DIR=../../data/demo
uvicorn app.main:app --reload --port 8001
```

Открой http://localhost:8001/docs: там можно вызвать `/index` и `/search` прямо из браузера.
Если в корне репозитория есть `.env`, переменные подхватятся из него.

Быстрая проверка из второго терминала:

```powershell
Invoke-RestMethod http://localhost:8001/health
$body = [Text.Encoding]::UTF8.GetBytes('{"question": "Сколько дней отпуска?", "top_k": 3}')
Invoke-RestMethod -Method Post http://localhost:8001/search -ContentType "application/json; charset=utf-8" -Body $body
```

## Тесты

```powershell
pytest            # из services/retrieval, venv активирован
```

Свои тесты клади в `tests/test_*.py`. В CI они запускаются автоматически.

## В Docker

Из **корня** репозитория:

```powershell
docker compose up -d --build retrieval     # только этот сервис
docker compose logs -f retrieval           # логи
docker compose up -d --build               # весь стек: gateway + retrieval + generation
```

Сервис доступен на http://localhost:8001, весь стек — на http://localhost:8000.

## Стало лучше или хуже? Твои метрики

Метрики поиска считаются отдельным этапом eval — `retrieval`: вопросы идут прямо в `POST /search`
твоего сервиса, без gateway и LLM. Хватит поднятого retrieval-сервиса (локально или `docker compose up -d retrieval`).
Из корня репозитория:

```powershell
python eval/run_eval.py --stage retrieval                            # HitRate@1/3/5/10, Recall@5/10, MRR, nDCG, время
python eval/run_eval.py --stage retrieval --reindex                  # + время индексации (лимит контракта — 5 мин)
python eval/run_eval.py --stage retrieval --retriever bm25,semantic  # baseline из ТЗ против твоего метода
python eval/run_eval.py --stage retrieval --dataset путь\к\dev_questions_A_evidence_final.jsonl --data-dir /data/host/datasets/A
```

**Свои метрики** (гипотезы, особые срезы — по категориям вопросов, по типу документов, качество чанков и т. п.)
пиши в `eval/suites/retrieval/`: скопируй `_template.py` в `<имя>.py`, и набор подхватится сам — локально и в CI.
Уже есть `ranking.py` (качество выдачи) и `performance.py` (время поиска и индексации).

Улучшил метрики → `python eval/run_eval.py --stage retrieval --update-baseline` и закоммить
`eval/baselines/retrieval/*.json` в тот же PR: новая планка станет обязательной для CI.
Формат твоей dev-выборки (`expected_doc_ids`, `expected_evidence`) eval понимает как есть.
Подробности — в [`eval/README.md`](../../eval/README.md).
