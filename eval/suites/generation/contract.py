"""Надёжность generation-сервиса (участник 2): без ошибок и в пределах времени."""
from evalkit import Metric, Record, SuiteResult, percentile, ratio

NAME = "contract"
GENERATE_LIMIT_SEC = 50  # gateway ждёт generation 50 с, весь /ask — не больше 60 с


def evaluate(records: list[Record]) -> SuiteResult:
    lat = [r.latency_sec for r in records if r.ok]
    errors = [r for r in records if not r.ok or r.response.get("status") == "error"]
    failures = [f"{r.label()} — {str(r.error or (r.response or {}).get('error_message') or f'HTTP {r.http_status}')[:300]}"
                for r in errors]
    return SuiteResult([
        Metric("error_rate", ratio(len(errors), len(records)), higher_is_better=False, max_allowed=0,
               description="status=error или HTTP-ошибка (должно быть 0)"),
        Metric("latency_p50", percentile(lat, 0.5), higher_is_better=False, gate=False, fmt="sec"),
        Metric("latency_p95", percentile(lat, 0.95), higher_is_better=False, gate=False, fmt="sec"),
        Metric("latency_max", max(lat) if lat else None, higher_is_better=False, gate=False, fmt="sec",
               max_allowed=GENERATE_LIMIT_SEC, description="gateway ждёт генерацию не больше 50 с"),
    ], failures)
