"""Качество поиска по retrieved из /ask (как в контракте проверки): HitRate@5, Recall@5, MRR@5."""
from evalkit import Metric, Record, SuiteResult, ratio

NAME = "retrieval"
K = 5


def evaluate(records: list[Record]) -> SuiteResult:
    hits = total = 0
    recall_sum = rr_sum = 0.0
    failures = []
    for r in records:
        expected = set(r.item.get("expected_doc_ids") or [])
        if not expected:
            continue  # вопросы «без ответа» сюда не входят
        total += 1
        top = r.local_retrieved[:K]
        found = expected & set(top)
        if found:
            hits += 1
        else:
            failures.append(f"{r.label()} — ждали {sorted(expected)}, в top-{K}: {top}")
        recall_sum += len(found) / len(expected)
        rr_sum += next((1 / (i + 1) for i, d in enumerate(top) if d in expected), 0.0)
    return SuiteResult([
        Metric("hit_rate@5", ratio(hits, total), description="есть хотя бы один нужный документ в top-5"),
        Metric("recall@5", None if total == 0 else recall_sum / total, description="доля найденных нужных документов"),
        Metric("mrr@5", None if total == 0 else rr_sum / total, description="насколько высоко первый нужный документ"),
    ], failures)
