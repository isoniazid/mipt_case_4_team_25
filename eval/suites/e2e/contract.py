"""Соответствие ответов /ask единому контракту проверки + время ответа."""
from evalkit import Metric, Record, SuiteResult, percentile, ratio

NAME = "contract"
STATUSES = {"answered", "insufficient_evidence", "error"}
EXTERNAL = {"ok", "disabled", "unavailable", "timeout", "error"}
ASK_LIMIT_SEC = 60


def violations(r: Record) -> list[str]:
    if r.error:
        return [f"запрос не выполнен: {r.error}"]
    if r.http_status != 200:
        return [f"HTTP {r.http_status}"]
    resp, out = r.response, []
    for key in ("status", "answer", "sources", "retrieved", "external_source"):
        if key not in resp:
            out.append(f"нет поля {key}")
    if resp.get("status") not in STATUSES:
        out.append(f"status={resp.get('status')!r}")
    if not isinstance(resp.get("retrieved"), list):
        out.append("retrieved не список")
    else:
        if not resp["retrieved"] and r.item.get("expected_doc_ids"):
            out.append("retrieved пустой")
        for x in resp["retrieved"]:
            missing = [k for k in ("doc_id", "source_type", "rank", "score", "excerpt") if k not in x]
            if missing:
                out.append(f"в retrieved нет {missing}")
                break
    for s in resp.get("sources") or []:
        missing = [k for k in ("doc_id", "source_type", "excerpt", "url") if k not in s]
        if missing:
            out.append(f"в sources нет {missing}")
            break
    ext = resp.get("external_source") or {}
    if not isinstance(ext.get("used"), bool) or ext.get("status") not in EXTERNAL:
        out.append(f"external_source={ext}")
    if r.item.get("mode", "local_only") == "local_only" and ext.get("used"):
        out.append("local_only, но external_source.used=true")
    if r.latency_sec > ASK_LIMIT_SEC:
        out.append(f"ответ за {r.latency_sec:.1f} с > {ASK_LIMIT_SEC} с")
    return out


def evaluate(records: list[Record]) -> SuiteResult:
    failures, bad = [], 0
    for r in records:
        v = violations(r)
        if v:
            bad += 1
            failures.append(f"{r.label()} — {'; '.join(v)}")
    lat = sorted(r.latency_sec for r in records)
    pct = lambda p: percentile(lat, p)  # noqa: E731
    errors = sum(1 for r in records if r.ok and r.response.get("status") == "error")
    # status=error — сервис команды не ответил или упал (текст причины — в error_message)
    failures += [f"{r.label()} — status=error: {r.response.get('error_message')}"
                 for r in records if r.ok and r.response.get("status") == "error"][:5]
    return SuiteResult([
        Metric("contract_violations", float(bad), higher_is_better=False, max_allowed=0, fmt="num",
               description="ответы, нарушающие контракт (должно быть 0)"),
        Metric("error_rate", ratio(errors, len(records)), higher_is_better=False, max_allowed=0,
               description="status=error: сервис команды не ответил или упал (должно быть 0)"),
        Metric("latency_p50", pct(0.5), higher_is_better=False, gate=False, fmt="sec"),
        Metric("latency_p95", pct(0.95), higher_is_better=False, gate=False, fmt="sec"),
        Metric("latency_max", lat[-1] if lat else None, higher_is_better=False, gate=False,
               max_allowed=ASK_LIMIT_SEC, fmt="sec", description="контракт: не больше 60 с"),
    ], failures)
