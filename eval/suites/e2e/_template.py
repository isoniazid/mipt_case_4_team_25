"""ШАБЛОН своего набора проверок этапа e2e (весь конвейер через gateway). Скопируйте в suites/e2e/<имя>.py
(без «_» в начале) — он подхватится сам: python eval/run_eval.py --stage e2e

Каждая запись Record — один вопрос датасета и ответ /ask:
  r.item          — строка датасета (свои поля добавляйте в JSONL как угодно)
  r.response      — JSON ответа (status, answer, sources, retrieved, external_source, retriever, generator, ...)
  r.ok            — HTTP 200 и ответ разобран
  r.local_retrieved, r.source_doc_ids, r.latency_sec, r.combo
Метрики сравниваются с baseline (eval/baselines/e2e/): gate=True — ухудшение больше tolerance валит CI.
"""
from evalkit import Metric, Record, SuiteResult, ratio

NAME = "my_suite"


def evaluate(records: list[Record]) -> SuiteResult:
    good = sum(1 for r in records if r.ok and len(r.response.get("answer", "")) < 2000)
    return SuiteResult([
        Metric("short_answers", ratio(good, len(records)), description="ответ короче 2000 символов"),
    ])
