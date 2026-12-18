"""Расчет Text Evidence Recall@5."""

import argparse
import json
from pathlib import Path
from collections import defaultdict

import pandas as pd


def normalize_text(text):
    return " ".join(text.split())


def evaluate(engine, report):
    rows = []

    for run in report["stages"]["retrieval"]["runs"]:
        for record in run["records"]:

            question = record["item"]
            assert record["http_status"] == 200

            # Отбираем первые пять чанков
            results = sorted(
                record["response"]["results"],
                key=lambda x: x["rank"]
            )[:5]

            retrieved_texts = defaultdict(list)

            for chunk in results:
                retrieved_texts[chunk["doc_id"]].append(
                    normalize_text(chunk["text"])
                )

            # Группируем альтернативные доказательства
            groups = defaultdict(list)

            for evidence in question["expected_evidence"]:
                groups[evidence["evidence_id"]].append(evidence)

            assert groups

            covered = 0

            for alternatives in groups.values():
                found = False

                for evidence in alternatives:
                    gold = normalize_text(evidence["text"])
                    assert gold

                    if any(
                        gold in text
                        for text in retrieved_texts.get(
                            evidence["doc_id"], []
                        )
                    ):
                        found = True
                        break

                covered += int(found)

            rows.append({
                "engine": engine,
                "method": run["combo"],
                "question_id": question["id"],
                "evidence_groups": len(groups),
                "covered_groups": covered,
                "text_evidence_recall_at_5": covered / len(groups)
            })

    return rows


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--simple", type=Path, required=True)
    parser.add_argument("--team", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)

    args = parser.parse_args()
    rows = []

    for engine, path in [
        ("simple", args.simple),
        ("team", args.team)
    ]:
        report = json.loads(path.read_text(encoding="utf-8"))
        rows.extend(evaluate(engine, report))

    details = pd.DataFrame(rows)

    # Макроусреднение по вопросам
    summary = (
        details.groupby(["engine", "method"])
        .agg(
            questions=("question_id", "count"),
            evidence_groups=("evidence_groups", "sum"),
            covered_groups=("covered_groups", "sum"),
            text_evidence_recall_at_5=(
                "text_evidence_recall_at_5", "mean"
            )
        )
        .reset_index()
    )

    summary["text_evidence_recall_at_5"] *= 100

    args.output.mkdir(parents=True, exist_ok=True)

    details.to_csv(
        args.output / "text_evidence_details.csv",
        index=False
    )

    summary.to_csv(
        args.output / "text_evidence_summary.csv",
        index=False
    )

    print(summary.to_string(index=False))


if __name__ == "__main__":
    main()
