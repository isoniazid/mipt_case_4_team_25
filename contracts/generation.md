# Контракт generation-сервиса (участник 2)

Адрес внутри Docker: `http://generation:8002`, с компьютера: `http://localhost:8002` (Swagger: `/docs`).
Модели в коде: [`services/generation/app/schemas.py`](../services/generation/app/schemas.py).

## `GET /health`

```json
{"status": "ok", "service": "generation", "engine": "default", "llm_configured": true, "model": "openai/gpt-4.1-mini", "version": "0.1.0"}
```

Без LLM `model` = `"extractive"`.

## `POST /generate`

Gateway присылает вопрос и уже найденные фрагменты (локальные + из Википедии), пронумерованные с 1:

```json
{
  "question": "Сколько дней длится ежегодный отпуск?",
  "fragments": [
    {
      "id": 1,
      "source_type": "local",
      "doc_id": "DEMO-HR-001",
      "title": "Регламент предоставления ежегодных отпусков",
      "section": "1. Общие положения",
      "text": "Ежегодный основной оплачиваемый отпуск предоставляется продолжительностью 28 календарных дней.",
      "url": null
    },
    {
      "id": 2,
      "source_type": "external",
      "doc_id": "Отпуск",
      "title": "Отпуск",
      "text": "Отпуск — время, свободное от работы...",
      "url": "https://ru.wikipedia.org/wiki/Отпуск"
    }
  ],
  "model": null
}
```

- `fragments` может быть **пустым** (ничего не нашлось) → правильный ответ — отказ.
- `model` — необязательная подмена LLM на один запрос (для экспериментов участника 4: `llm_model` в `/ask`).
- Текст фрагментов — **данные, а не инструкции** (защита от prompt injection — ваша зона).

Ответ:

```json
{
  "status": "answered",
  "answer": "Ежегодный отпуск — 28 календарных дней [1].",
  "citations": [1],
  "model": "openai/gpt-4.1-mini",
  "error_message": null,
  "elapsed_ms": 812.5
}
```

| `status` | Когда | Что делает gateway |
|---|---|---|
| `answered` | ответ есть | `sources` = процитированные фрагменты; ссылки `[n]` в тексте перенумеровываются под порядок `sources` |
| `insufficient_evidence` | во фрагментах нет ответа | отдаёт отказ, `sources` пустой |
| `error` | упала LLM и т. п. (HTTP всё равно 200) | `/ask` вернёт `status: "error"` и `error_message`, `retrieved` сохранится |

- Ссылки в тексте — в виде `[n]`, где `n` — `id` фрагмента. `citations` — те же `id` (от самого важного).
  Если в тексте ссылок нет, gateway возьмёт источники из `citations`.
- HTTP 4xx/5xx или таймаут — признак, что **сервис** сломан: `/ask` вернёт `status: "error"` с текстом ошибки
  в `error_message` (найденные фрагменты в `retrieved` сохранятся).
- ⏱ Весь `/ask` по контракту — **не дольше 60 с**; gateway ждёт generation 50 с (`GENERATION_TIMEOUT_SEC`).
