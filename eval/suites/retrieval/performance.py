"""Скорость и надёжность поиска (участник 1): время ответа /search и время индексации.

Время индексации считается, только если eval сам вызвал POST /index (флаг --reindex или --data-dir).
Контракт: весь POST /index — не дольше 5 минут (у gateway запас: 290 с).
"""
from evalkit import Context, Metric, Record, SuiteResult, percentile, ratio

NAME = "performance"
INDEX_LIMIT_SEC = 290


def evaluate(records: list[Record], ctx: Context) -> SuiteResult:
    lat = [r.latency_sec for r in records if r.ok]
    errors = [r for r in records if not r.ok]
    index = ctx.index or {}
    metrics = [
        Metric("error_rate", ratio(len(errors), len(records)), higher_is_better=False, max_allowed=0,
               description="запросы /search, завершившиеся ошибкой (должно быть 0)"),
        Metric("search_latency_p50", percentile(lat, 0.5), higher_is_better=False, gate=False, fmt="sec"),
        Metric("search_latency_p95", percentile(lat, 0.95), higher_is_better=False, gate=False, fmt="sec",
               max_allowed=10, description="gateway ждёт поиск 10 с"),
    ]
    if index:
        metrics += [
            Metric("index_time", index.get("elapsed_sec"), higher_is_better=False, gate=False, fmt="sec",
                   max_allowed=INDEX_LIMIT_SEC, description="POST /index (контракт: ≤ 5 мин)"),
            Metric("documents_indexed", float(index.get("documents_indexed") or 0), gate=False, fmt="num",
                   description="сколько документов проиндексировано"),
            Metric("index_issues", float(len(index.get("issues") or [])), higher_is_better=False, gate=False, fmt="num",
                   description="проблемные файлы при индексации"),
        ]
    failures = [f"{r.label()} — {describe_error(r)}" for r in errors]
    return SuiteResult(metrics, failures)


def describe_error(r: Record) -> str:
    if r.error:
        return r.error
    return f"HTTP {r.http_status}: {str((r.response or {}).get('error_message'))[:300]}"
