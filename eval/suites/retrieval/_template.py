"""ШАБЛОН своего набора проверок этапа retrieval. Скопируйте в suites/retrieval/<имя>.py (без «_» в начале) —
он подхватится сам: python eval/run_eval.py --stage retrieval

Каждая запись Record — один вопрос датасета и ответ сервиса:
  r.item          — строка датасета (свои поля добавляйте в JSONL как угодно)
  r.response — ответ POST /search: {"method", "results": [{"chunk_id", "doc_id", "rank", "score", "text", ...}]}
  r.local_retrieved — doc_id документов в порядке ранга (чанки схлопнуты)
  ctx.index — ответ POST /index, если eval индексировал сам (--reindex / --data-dir), иначе None
  r.ok            — HTTP 200 и ответ разобран; r.latency_sec, r.combo
Второй аргумент ctx необязателен: ctx.profile (llm / nollm / any), ctx.health (ответ /health сервиса).
Метрики сравниваются с baseline (eval/baselines/retrieval/): gate=True — ухудшение больше tolerance валит CI.
"""
from evalkit import Context, Metric, Record, SuiteResult, ratio

NAME = "my_suite"


def evaluate(records: list[Record], ctx: Context) -> SuiteResult:
    top1 = sum(1 for r in records if r.ok and r.local_retrieved[:1] == (r.item.get("expected_doc_ids") or [None])[:1])
    scored = sum(1 for r in records if r.item.get("expected_doc_ids"))
    return SuiteResult([
        Metric("exact_top1", ratio(top1, scored), description="первый expected_doc_id стоит первым"),
    ])
