"""Качество поиска (участник 1): документ нужен в топе выдачи retrieval-сервиса.

Считается по POST /search напрямую, без gateway и LLM. Выдача — чанки; они схлопываются в документы
в порядке ранга (как gateway собирает retrieved). Вопросы без expected_doc_ids (отказные) не участвуют.
HitRate@5 и Recall@5 — те же, что организаторы считают по retrieved из /ask.
"""
import math

from evalkit import Metric, Record, SuiteResult, ratio

NAME = "ranking"


def evaluate(records: list[Record]) -> SuiteResult:
    scored = [r for r in records if r.ok and r.item.get("expected_doc_ids")]
    hits = {k: 0 for k in (1, 3, 5, 10)}
    recall5 = recall10 = mrr = ndcg5 = 0.0
    failures = []
    for r in scored:
        expected = set(r.item["expected_doc_ids"])
        ranked = r.local_retrieved
        for k in hits:
            hits[k] += bool(expected & set(ranked[:k]))
        recall5 += len(expected & set(ranked[:5])) / len(expected)
        recall10 += len(expected & set(ranked[:10])) / len(expected)
        first = next((i for i, d in enumerate(ranked[:10], 1) if d in expected), None)
        mrr += 1 / first if first else 0
        dcg = sum(1 / math.log2(i + 1) for i, d in enumerate(ranked[:5], 1) if d in expected)
        ideal = sum(1 / math.log2(i + 1) for i in range(1, min(len(expected), 5) + 1))
        ndcg5 += dcg / ideal
        if not expected & set(ranked[:5]):
            failures.append(f"{r.label()} — ждали {sorted(expected)}, top-5: {ranked[:5]}")
    n = len(scored)
    avg = lambda x: x / n if n else None  # noqa: E731
    return SuiteResult([
        Metric("hit_rate@1", ratio(hits[1], n), description="нужный документ первым"),
        Metric("hit_rate@3", ratio(hits[3], n), description="нужный документ в top-3"),
        Metric("hit_rate@5", ratio(hits[5], n), description="нужный документ в top-5 (метрика организаторов)"),
        Metric("hit_rate@10", ratio(hits[10], n), gate=False, description="нужный документ в top-10"),
        Metric("recall@5", avg(recall5), description="доля нужных документов в top-5 (метрика организаторов)"),
        Metric("recall@10", avg(recall10), gate=False, description="доля нужных документов в top-10"),
        Metric("mrr@10", avg(mrr), description="насколько высоко первый нужный документ"),
        Metric("ndcg@5", avg(ndcg5), description="качество порядка в top-5"),
    ], failures)
