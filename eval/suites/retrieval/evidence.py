"""Оценка полноты текстового извлечения доказательств."""

from collections import defaultdict

from evalkit import Metric, Record, SuiteResult

NAME = "evidence"


def normalize_text(text):
    # Нормализуем только пробельные символы
    return " ".join(text.split())


def evaluate(records: list[Record]) -> SuiteResult:

    scores = []

    for r in records:

        # Как в ranking.py, исключаем неуспешные запросы
        # и вопросы без соответствующей эталонной разметки
        if not r.ok or not r.item.get("expected_evidence"):
            continue

        # Отбираем первые пять чанков без дедупликации
        results = sorted(
            r.response["results"],
            key=lambda x: x["rank"]
        )[:5]

        retrieved_texts = defaultdict(list)

        for chunk in results:
            retrieved_texts[chunk["doc_id"]].append(
                normalize_text(chunk["text"])
            )

        # Группируем альтернативные доказательства
        groups = defaultdict(list)

        for evidence in r.item["expected_evidence"]:
            groups[evidence["evidence_id"]].append(evidence)

        covered = 0

        for alternatives in groups.values():
            found = False

            for evidence in alternatives:
                gold = normalize_text(evidence["text"])
                assert gold, "Empty expected evidence"

                if any(
                    gold in text
                    for text in retrieved_texts.get(
                        evidence["doc_id"], []
                    )
                ):
                    found = True
                    break

            covered += int(found)

        scores.append(covered / len(groups))

    # Макроусреднение по вопросам
    value = sum(scores) / len(scores) if scores else None

    return SuiteResult([
        Metric(
            "text_evidence_recall@5",
            value,
            gate=False,
            description="Доля групп доказательств, полностью "
                        "найденных в первых пяти чанках"
        )
    ])
