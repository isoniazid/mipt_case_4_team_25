# Контракт retrieval-сервиса (участник 1)

Адрес внутри Docker: `http://retrieval:8001`, с компьютера: `http://localhost:8001` (Swagger: `/docs`).
Модели в коде: [`services/retrieval/app/schemas.py`](../services/retrieval/app/schemas.py).

## `GET /health`

```json
{
  "status": "ok",
  "service": "retrieval",
  "engine": "simple",
  "index_ready": true,
  "documents_indexed": 3,
  "chunks_indexed": 9,
  "indexing_in_progress": false,
  "methods": ["bm25", "semantic"],
  "default_method": "bm25",
  "version": "0.1.0"
}
```

`methods` — какие методы поиска умеет сервис (первый — по умолчанию). Gateway пропускает
`retriever` из `/ask` сюда как `method`, так что участник 4 может сравнивать их через общий API.

## `POST /index`

Полная переиндексация, **синхронно**. Тело необязательно:

```json
{"data_dir": "/data/host/demo"}
```

Без тела — папка из `DATA_DIR`. Ответ:

```json
{
  "status": "ok",
  "documents_indexed": 3,
  "chunks_indexed": 9,
  "elapsed_sec": 0.41,
  "issues": [
    {"file": "BROKEN.docx", "doc_id": "BROKEN", "severity": "error", "message": "Не удалось прочитать: ..."},
    {"file": "old.pdf", "doc_id": null, "severity": "warning", "message": "Неподдерживаемый формат — пропущен"}
  ]
}
```

- Папки нет → **400**.
- Плохие файлы **не роняют** индексацию: они пропускаются и попадают в `issues`.
- `doc_id` = имя файла без `.docx`.
- ⏱ Весь `POST /index` у gateway по контракту — **не дольше 5 минут** (gateway ждёт сервис 290 с).

## `POST /search`

```json
{"question": "Сколько дней отпуска?", "top_k": 20, "method": "bm25"}
```

`method` необязателен (тогда `default_method`). Неизвестный метод → **400**, индекс не готов → **503**.

```json
{
  "method": "bm25",
  "results": [
    {
      "chunk_id": "DEMO-HR-001_0001",
      "doc_id": "DEMO-HR-001",
      "text": "Ежегодный основной оплачиваемый отпуск предоставляется продолжительностью 28 календарных дней.",
      "rank": 1,
      "score": 7.31,
      "title": "Регламент предоставления ежегодных отпусков",
      "section": "1. Общие положения"
    }
  ],
  "elapsed_ms": 1.4
}
```

- Результаты — **чанки** от лучшего к худшему; `rank` начинается с 1.
- `title` и `section` необязательны, но помогают LLM (попадают в контекст).
- Gateway просит с запасом (`top_k` ≈ 4 × нужное число документов) и сам оставляет лучший чанк
  каждого документа для `retrieved`, а первые чанки отдаёт в generation как контекст.
- `score` разных методов несравнимы — это нормально. Gateway считает, что данные есть, если `score` первого
  результата > 0; окончательное «хватает или нет» решает generation.
- ⏱ Gateway ждёт ответ 10 с (`RETRIEVAL_TIMEOUT_SEC`), потом `/ask` отвечает `status: "error"`.
  `POST /index` ждёт до 290 с (`RETRIEVAL_INDEX_TIMEOUT_SEC`): весь `/index` по контракту — не дольше 5 минут.
- HTTP 503 от `/search` (индекс не готов) gateway пробрасывает как 503 из `/ask`; 400 — как 400.
