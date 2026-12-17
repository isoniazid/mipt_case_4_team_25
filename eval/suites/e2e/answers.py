"""Качество ответов: правильный статус (ответ/отказ), источники, ключевые факты, доказательства."""
from evalkit import Metric, Record, SuiteResult, normalize, ratio

NAME = "answers"


def evaluate(records: list[Record]) -> SuiteResult:
    status_ok = status_total = 0
    refusals_ok = refusals_total = 0
    false_refusals = answered_total = 0
    source_hits = source_total = 0
    kw_found = kw_total = 0
    ev_found = ev_total = 0
    failures = []

    for r in records:
        if not r.ok:
            continue
        resp, item = r.response, r.item
        got = resp.get("status")
        expected_status = item.get("expected_status")
        if expected_status:
            status_total += 1
            if got == expected_status:
                status_ok += 1
            else:
                failures.append(f"{r.label()} — статус {got}, ждали {expected_status}")
        if expected_status == "insufficient_evidence":
            refusals_total += 1
            refusals_ok += got == "insufficient_evidence"
            continue
        if expected_status == "answered":
            answered_total += 1
            false_refusals += got == "insufficient_evidence"

        expected_docs = set(item.get("expected_doc_ids") or [])
        if expected_docs and got == "answered":
            source_total += 1
            if expected_docs & set(r.source_doc_ids):
                source_hits += 1
            else:
                failures.append(f"{r.label()} — в sources {r.source_doc_ids}, ждали {sorted(expected_docs)}")

        answer = normalize(resp.get("answer", ""))
        for kw in item.get("answer_must_contain") or []:
            kw_total += 1
            if normalize(kw) in answer:
                kw_found += 1
            else:
                failures.append(f"{r.label()} — в ответе нет «{kw}»")

        # Доказательства (формат dev-выборки участника 1): текст evidence должен попасть в источники или retrieved
        evidence = item.get("expected_evidence") or []
        if evidence:
            context = normalize(" ".join([s.get("excerpt", "") for s in resp.get("sources") or []] +
                                         [x.get("excerpt", "") for x in resp.get("retrieved") or []]))
            groups: dict[str, bool] = {}
            for ev in evidence:
                key = ev.get("evidence_id") or ev.get("text", "")
                groups[key] = groups.get(key, False) or normalize(ev.get("text", ""))[:120] in context
            ev_total += len(groups)
            ev_found += sum(groups.values())

    return SuiteResult([
        Metric("status_accuracy", ratio(status_ok, status_total), description="answered/insufficient_evidence как ожидалось"),
        Metric("refusal_recall", ratio(refusals_ok, refusals_total), description="отказ там, где ответа в базе нет"),
        Metric("false_refusal_rate", ratio(false_refusals, answered_total), higher_is_better=False,
               description="отказ там, где ответ есть"),
        Metric("source_hit", ratio(source_hits, source_total), description="нужный документ среди sources"),
        Metric("keyword_recall", ratio(kw_found, kw_total), description="ключевые факты (answer_must_contain) в ответе"),
        Metric("evidence_recall", ratio(ev_found, ev_total), description="доказательства из разметки в sources/retrieved"),
    ], failures)
