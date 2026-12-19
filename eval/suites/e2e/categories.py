"""Разрез по категориям вопросов (single_hop, multi_hop, ambiguous, unanswerable, external_source, ...):
где именно система проседает. Метрики информационные (gate=False): категорий в датасетах разное число,
и маленькая категория из 3 вопросов не должна валить CI одним промахом.
"""
from collections import defaultdict

from evalkit import Metric, Record, SuiteResult, ratio

NAME = "categories"
K = 5


def evaluate(records: list[Record]) -> SuiteResult:
    by_cat: dict[str, list[Record]] = defaultdict(list)
    for r in records:
        by_cat[r.item.get("category") or "без категории"].append(r)

    metrics = []
    for cat in sorted(by_cat):
        recs = by_cat[cat]
        with_docs = [r for r in recs if r.item.get("expected_doc_ids")]
        hits = sum(1 for r in with_docs if set(r.item["expected_doc_ids"]) & set(r.local_retrieved[:K]))
        status_ok = sum(1 for r in recs if r.ok and r.response.get("status") == r.item.get("expected_status"))
        n = f"{len(recs)} вопр."
        if with_docs:
            metrics.append(Metric(f"{cat}.hit_rate@5", ratio(hits, len(with_docs)), gate=False, description=n))
        metrics.append(Metric(f"{cat}.status_accuracy", ratio(status_ok, len(recs)), gate=False, description=n))
    return SuiteResult(metrics)
