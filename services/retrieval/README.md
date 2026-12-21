# Retrieval-сервис (участник 1: данные, индексация, поиск)

Отдельный сервис на Python (FastAPI). Gateway отдаёт ему индексацию и поиск, а сам собирает ответ.
Контракт (что принимать и что отдавать): [`contracts/retrieval.md`](../../contracts/retrieval.md).

Внутри — только твой движок (`app/team_engine.py`: BM25 + E5 ONNX), встроенной заглушки больше нет.
**CI красный, пока нет твоих юнит-тестов** (раздел «Юнит-тесты движка» ниже) и пока не заполнен твой этап
пайплайна отбора (`eval/pipeline/retrieval.py`).

## Что где лежит

```
services/retrieval/
  app/
    main.py           HTTP: /health, /index, /search, автоиндексация при старте   ← не трогать
    schemas.py        контракт (поля запросов/ответов)                            ← не трогать без согласования
    engine.py         интерфейс движка; create_engine() возвращает твой движок
    team_engine.py    адаптер твоих bm25_retriever.py / semantic_retriever.py к интерфейсу сервиса
    bm25_retriever.py, semantic_retriever.py, onnx_encoder.py   твой поиск
  configs/            твои yaml-конфиги
  tests/
    test_contract.py  проверки контракта HTTP (не удалять)
    test_unit_tests_required.py  сторож: падает, пока нет твоих юнит-тестов (не удалять)
  tests_team/         ТВОИ юнит-тесты движка — создай папку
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

## Юнит-тесты движка (обязательно)

`tests/test_contract.py` проверяет только HTTP-обвязку, а логику поиска сейчас не проверяет ничего.
Поэтому в `tests/` стоит сторож `test_unit_tests_required.py`: **pytest сервиса падает, пока в
`tests_team/` (или `tests/`) нет хотя бы 5 твоих тестов.** Как напишешь — он позеленеет сам, удалять не надо.

Создай `services/retrieval/tests_team/test_*.py` (CI запускает эту папку отдельным прогоном, свой
`conftest.py` в ней можно). Что стоит покрыть:

| Что | Зачем |
|---|---|
| BM25 на корпусе из 2–3 документов: скор не отрицательный, нужный документ первым | регрессия на баг с IDF: сейчас на маленьком корпусе BM25 даёт отрицательные скоры и путает порядок (тест участника 4 `test_index_other_folder_switches_corpus` выдаёт из-за этого предупреждение) |
| нарезка: фрагменты не длиннее лимита токенов, текст не теряется, таблицы попадают во фрагменты | качество фрагментов = качество поиска |
| битый, пустой `.docx`, повтор `doc_id` → запись в `issues`, остальные документы проиндексированы | требование контракта: индексация не падает из-за одного файла |
| смена корпуса: после `reindex` другой папки в выдаче только новые документы | на приёмке Dataset A меняют на Dataset B |
| кэш E5 на диске: тот же корпус — загрузка, другой — пересборка (`corpus.sha256`) | чтобы не отдавать индекс от чужого корпуса |
| `semantic` находит перефразированный вопрос, на котором `bm25` промахивается | смысл E5 как такового |

Тесты, которым нужна модель E5, пометь `@pytest.mark.slow` (маркер зарегистрирован в `pytest.ini`):
быстрые (BM25, нарезка, битые файлы) гоняются всегда. Пример начала:

```python
# services/retrieval/tests_team/test_bm25.py
from pathlib import Path
from docx import Document
from app.bm25_retriever import BM25Retriever
from app.team_engine import CONFIGS

def make(d: Path, name: str, text: str):
    doc = Document(); doc.add_paragraph(text); doc.save(str(d / f"{name}.docx"))

def test_bm25_small_corpus_scores_are_positive(tmp_path):
    make(tmp_path, "A", "Ежегодный отпуск 28 календарных дней")
    make(tmp_path, "B", "Пароль не короче 12 символов")
    r = BM25Retriever(str(CONFIGS / "bm25_config.yaml"))
    r.reindex(str(tmp_path))
    hits = r.search("сколько дней отпуска", top_k=2)
    assert hits[0]["doc_id"] == "A"
    assert hits[0]["score"] > 0      # сейчас, скорее всего, упадёт — это и есть баг с IDF
```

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

Свои юнит-тесты клади в `tests_team/test_*.py` (или `tests/test_*.py`). В CI они запускаются автоматически:
`tests/` — одним прогоном, каждая папка `tests_*/` — отдельным.

```powershell
pytest tests_team -o addopts=        # только твои
pytest tests_team -m "not slow"      # без тестов с моделью E5
```

## В Docker

Из **корня** репозитория:

```powershell
docker compose up -d --build retrieval     # только этот сервис
docker compose logs -f retrieval           # логи
docker compose up -d --build               # весь стек: gateway + retrieval + generation
```

Сервис доступен на http://localhost:8001, весь стек — на http://localhost:8000.

## Твой этап в пайплайне CI — `eval/pipeline/retrieval.py`

После мержа в `main` CI запускает пайплайн отбора (`eval/run_pipeline.py`). Твой этап — файл
[eval/pipeline/retrieval.py](../../eval/pipeline/retrieval.py), в нём две функции:

- `select_top(ctx)` → список лучших методов поиска (`RetrievalCandidate`), не больше `ctx.top_n` (по умолчанию 3), лучшие первыми.
  Они уходят участнику 4, который проверяет все комбинации с топом другого этапа и выбирает победителя.
- `summary(ctx)` → Markdown-саммари твоих проверок: по каким критериям и почему выбраны эти. Печатается в CI.

Как проверять и по каким критериям выбирать — решаешь ты. **Пока в файле `raise NotImplementedError`, CI красный.**
Рабочий пример (готовые метрики `eval/suites/` + сравнение с baseline) — `eval/pipeline/examples/retrieval.py`:
можно скопировать к себе и поправить. Пул кандидатов и наборы
вопросов — твоя секция в [eval/ci.toml](../../eval/ci.toml). Под рукой: `ctx.pool()`, `ctx.measure(кандидат)`,
`ctx.search(q, method=...)`, `ctx.state`, `ctx.fail("...")` — подробно в [eval/README.md](../../eval/README.md#пайплайн-отбора).

```powershell
python eval/run_pipeline.py --stage retrieval               # только твой этап (стек поднят)
python eval/run_pipeline.py --stage retrieval --limit 5     # быстро
```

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

## Запуск с OpenSearch

Запуск всего стека из корня репозитория:

```bash
docker compose -f docker-compose.yml -f docker-compose.opensearch.yml --profile opensearch up -d --build
```

Запуск только Retrieval и OpenSearch:

```bash
docker compose -f docker-compose.yml -f docker-compose.opensearch.yml --profile opensearch up -d --build retrieval
```

Остановка с сохранением индексов:

```bash
docker compose -f docker-compose.yml -f docker-compose.opensearch.yml --profile opensearch down
```

Не используйте down -v, если необходимо сохранить индексы.

| Переменная | Значение по умолчанию |
|---|---|
| RETRIEVAL_ENGINE | team |
| OPENSEARCH_URL | http://opensearch:9200 (Docker) |
| OPENSEARCH_INDEX_PREFIX | rag-retrieval |

Дополнительная конфигурация автоматически выбирает движок
opensearch и ожидает готовности OpenSearch.

Индексы хранятся в Docker volume rag-opensearch-data.

Тестовая конфигурация: один узел, JVM heap 2 ГБ,
mmap и встроенная защита отключены.
Порт OpenSearch наружу не опубликован.

Результаты экспериментов:
[Отчёт OpenSearch](../../retrieval/integration_eval/opensearch/README.md).

## Гибридный поиск

При использовании TeamEngine или OpenSearchEngine
доступны следующие методы:

| Метод API | Описание |
| --- | --- |
| bm25 | Лексический поиск |
| semantic | Семантический поиск E5 |
| rrf | Объединение обратных рангов |
| weighted_fusion | Взвешенное объединение оценок |

Гибридные методы доступны при наличии BM25 и E5
с совместимыми параметрами чанкинга.

Метод по умолчанию остаётся bm25 при отсутствии
переопределения через RETRIEVAL_DEFAULT_METHOD.

Список доступных методов возвращается GET /health.

Для выбора гибридного метода передайте его название
в поле method запроса POST /search.

Пример запроса:

    {
      "question": "Как оформить отпуск?",
      "top_k": 5,
      "method": "rrf"
    }

Параметры гибридного поиска задаются в
`configs/hybrid_config.yaml`.

| Параметр | Значение |
| --- | ---: |
| Число кандидатов каждого исходного метода | 200 |
| Глубина RRF | 100 |
| Константа k для RRF | 10 |
| Глубина Weighted Fusion | 125 |
| Вес BM25 для Weighted Fusion | 0.6 |

Гибридные методы возвращают полные тексты исходных
чанков и не требуют отдельного индекса.

Подробные результаты экспериментов:
[Гибридный поиск BM25 + E5](../../retrieval/integration_eval/hybrid/README.md).
