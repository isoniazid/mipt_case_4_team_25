"""ШАБЛОН своего набора проверок этапа generation. Скопируйте в suites/generation/<имя>.py (без «_» в начале) —
он подхватится сам: python eval/run_eval.py --stage generation

Каждая запись Record — один вопрос датасета и ответ сервиса:
  r.item          — строка датасета (свои поля добавляйте в JSONL как угодно)
  r.response — ответ POST /generate: {"status", "answer", "citations", "model", "error_message"}
  r.item["fragments"] — контекст, который получила LLM (из датасета demo_generation.jsonl)
  r.ok            — HTTP 200 и ответ разобран; r.latency_sec, r.combo
Второй аргумент ctx необязателен: ctx.profile (llm / nollm / any), ctx.health (ответ /health сервиса).
Метрики сравниваются с baseline (eval/baselines/generation/): gate=True — ухудшение больше tolerance валит CI.
"""
from evalkit import Context, Metric, Record, SuiteResult, ratio

NAME = "my_suite"


def evaluate(records: list[Record], ctx: Context) -> SuiteResult:
    good = sum(1 for r in records if r.ok and len(r.response.get("answer", "")) < 1500)
    return SuiteResult([
        Metric("short_answers", ratio(good, len(records)), description="ответ короче 1500 символов"),
    ])
