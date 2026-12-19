"""Оценка и отбор методов поиска для итогового RAG-пайплайна."""

from __future__ import annotations

import math

from .kit import RetrievalCandidate, StageContext, mean, table


# Метрики в порядке убывания приоритета.
RANKING = (
    "text_evidence_recall@5",
    "recall@5",
    "hit_rate@5",
    "ndcg@5",
    "mrr@10",
    "search_latency_p95",
)


def select_top(ctx: StageContext) -> list[RetrievalCandidate]:
    """Оценить доступные методы и вернуть лучших кандидатов."""

    rows = []

    # Оцениваем каждый доступный метод штатными метриками.
    for cand in ctx.pool():
        measurements = ctx.measure(cand)

        # Собираем нарушения обязательных порогов и baseline.
        problems = [
            f"{m.dataset}: {problem}"
            for m in measurements
            for problem in m.regressions
        ]

        if not measurements:
            problems.append("Отсутствуют результаты измерений")

        # Рассчитываем средние значения метрик по наборам.
        metrics = {
            name: mean(m.get(name) for m in measurements)
            for name in RANKING
        }

        # Проверяем наличие обязательных метрик качества и скорости.
        # Доказательная разметка может отсутствовать в датасете.
        for name in RANKING[1:]:
            value = metrics[name]
            if value is None or not math.isfinite(value):
                problems.append(f"Нет корректного значения {name}")

        rows.append({
            "candidate": cand,
            "measurements": measurements,
            "metrics": metrics,
            "problems": problems,
        })

    # Сохраняем результаты для формирования отчёта.
    ctx.state["rows"] = rows

    # Исключаем кандидатов, не прошедших обязательные проверки.
    eligible = [row for row in rows if not row["problems"]]

    for row in rows:
        if row["problems"]:
            ctx.warn(
                f"Метод {row['candidate'].method} исключён: "
                + "; ".join(row["problems"])
            )

    if not eligible:
        ctx.fail("Ни один метод поиска не прошёл обязательные проверки")
        ctx.state["selected"] = []
        return []

    # Используем доказательную метрику только при наличии
    # корректных значений у всех допущенных кандидатов.
    evidence_available = all(
        row["metrics"][RANKING[0]] is not None
        and math.isfinite(row["metrics"][RANKING[0]])
        for row in eligible
    )

    active_metrics = RANKING if evidence_available else RANKING[1:]

    if not evidence_available:
        ctx.warn(
            "Text Evidence Recall@5 недоступна для сопоставления "
            "всех допущенных методов"
        )

    ctx.state["active_metrics"] = active_metrics

    # Для метрик качества большее значение лучше.
    # Для времени поиска меньшее значение лучше.
    def ranking_key(row):
        return tuple(
            -row["metrics"][name]
            if name == "search_latency_p95"
            else row["metrics"][name]
            for name in active_metrics
        )

    # При полном равенстве метрик используем название метода
    # для воспроизводимого порядка результатов.
    eligible.sort(key=lambda row: row["candidate"].method)
    eligible.sort(key=ranking_key, reverse=True)

    # Возвращаем не более top_n допущенных кандидатов.
    selected = [
        RetrievalCandidate(
            method=row["candidate"].method,
            note=f"Место {i} по результатам оценки Retrieval",
        )
        for i, row in enumerate(eligible[:ctx.top_n], start=1)
    ]

    ctx.state["selected"] = selected
    return selected


def summary(ctx: StageContext) -> str:
    """Сформировать отчёт об оценке и отборе методов поиска."""

    rows = ctx.state.get("rows", [])
    selected = ctx.state.get("selected", [])
    active_metrics = ctx.state.get("active_metrics", ())

    positions = {
        cand.method: i
        for i, cand in enumerate(selected, start=1)
    }

    def format_metric(name, value):
        if value is None or not math.isfinite(value):
            return "н/д"
        if name == "search_latency_p95":
            return f"{value:.4f} с"
        return f"{value * 100:.2f}%"

    # Формируем сводную таблицу по всем кандидатам.
    result_rows = []

    for row in rows:
        method = row["candidate"].method

        baseline_missing = [
            m.dataset
            for m in row["measurements"]
            if not m.baseline
        ]

        if row["problems"]:
            status = "Исключён: " + "; ".join(row["problems"])
        elif baseline_missing:
            status = "Допущен; нет baseline: " + ", ".join(
                baseline_missing
            )
        else:
            status = "Допущен"

        result_rows.append([
            method,
            *[
                format_metric(name, row["metrics"][name])
                for name in RANKING
            ],
            status,
            positions.get(method, "Нет"),
        ])

    lines = [
        "### Методика отбора",
        "",
        "Наборы вопросов: " + ", ".join(
            d.name for d in ctx.datasets
        ),
        "",
        "Сначала проверяются обязательные пороги и baseline.",
        "Затем допущенные методы ранжируются последовательно "
        "по следующим метрикам:",
        "",
        " > ".join(active_metrics) or "Нет допущенных методов",
        "",
        "Метрики усредняются по наборам вопросов.",
        "Для времени поиска предпочтительно меньшее значение.",
        "",
        "### Сводные результаты",
        "",
        table(
            ["Метод", *RANKING, "Допуск", "Место в топе"],
            result_rows,
        ),
        "",
        "### Результаты по отдельным наборам",
        "",
    ]

    # Показываем метрики отдельно по каждому набору вопросов.
    detail_rows = []

    for row in rows:
        for m in row["measurements"]:
            detail_rows.append([
                row["candidate"].method,
                m.dataset,
                *[
                    format_metric(name, m.get(name))
                    for name in RANKING
                ],
                format_metric("error_rate", m.get("error_rate")),
                "; ".join(m.regressions) or "Нет",
            ])

    lines.append(table(
        [
            "Метод",
            "Набор",
            *RANKING,
            "Error rate",
            "Нарушения",
        ],
        detail_rows,
    ))

    # Добавляем сведения об индексации, если она измерялась.
    index = ctx.index_info or {}

    if index:
        lines.extend([
            "",
            "### Индексация",
            "",
            f"- Документов: {index.get('documents_indexed', 'н/д')}",
            f"- Фрагментов: {index.get('chunks_indexed', 'н/д')}",
            f"- Время, с: {index.get('elapsed_sec', 'н/д')}",
        ])

    return "\n".join(lines)
