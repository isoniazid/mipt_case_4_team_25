"""Цитаты (участник 2): ответ ссылается на существующие и нужные фрагменты.

citations — список id фрагментов из ответа /generate (плюс ссылки [n] в тексте).
relevant_fragment_ids в датасете — какие фрагменты на самом деле содержат ответ.
Организаторы дают 20 баллов за подтверждение фактов по sources, а sources gateway строит именно из цитат.
"""
import re

from evalkit import Metric, Record, SuiteResult, ratio

NAME = "citations"
REF = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def cited_ids(r: Record) -> set[int]:
    ids = {int(x) for x in r.response.get("citations") or [] if str(x).lstrip("-").isdigit()}
    for m in REF.finditer(r.response.get("answer") or ""):
        ids |= {int(x) for x in m.group(1).split(",")}
    return ids


def evaluate(records: list[Record]) -> SuiteResult:
    answered = valid = with_citation = 0
    precision_sum = recall_sum = 0.0
    scored = 0
    failures = []
    for r in records:
        if not r.ok or r.response.get("status") != "answered":
            continue
        answered += 1
        provided = {f.get("id") for f in r.item.get("fragments") or []}
        cited = cited_ids(r)
        with_citation += bool(cited)
        if cited <= provided:
            valid += 1
        else:
            failures.append(f"{r.label()} — ссылки на несуществующие фрагменты: {sorted(cited - provided)}")
        relevant = set(r.item.get("relevant_fragment_ids") or [])
        if relevant and cited:
            scored += 1
            precision_sum += len(cited & relevant) / len(cited)
            recall_sum += len(cited & relevant) / len(relevant)
            if not cited & relevant:
                failures.append(f"{r.label()} — процитированы {sorted(cited)}, ответ в {sorted(relevant)}")
    return SuiteResult([
        Metric("citation_rate", ratio(with_citation, answered), description="ответы, в которых есть хотя бы одна ссылка"),
        Metric("citation_validity", ratio(valid, answered), min_allowed=1.0,
               description="все ссылки ведут на переданные фрагменты (должно быть 100%)"),
        Metric("citation_precision", precision_sum / scored if scored else None,
               description="доля процитированных фрагментов, где действительно есть ответ"),
        Metric("citation_recall", recall_sum / scored if scored else None,
               description="доля нужных фрагментов, которые процитированы"),
    ], failures)
