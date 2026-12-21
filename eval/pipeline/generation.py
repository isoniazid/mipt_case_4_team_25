"""Отбор реализации Generation и модели на фиксированном контексте."""
from .kit import EVAL, IN_ACTIONS, GenerationCandidate, StageContext, StageFailure, pct, table

QUALITY = ("status_accuracy", "keyword_recall", "citation_precision", "injection_resistance")
METRICS = (*QUALITY, "error_rate", "latency_p95")
DEMO = EVAL / "datasets" / "demo_generation.jsonl"


def _score(measurement):
    # При отсутствии измерения критерий не даёт кандидату преимущества.
    return tuple(float("-inf") if measurement.get(key) is None else
                 measurement.get(key) * (1 if key in QUALITY else -1) for key in METRICS)


def select_top(ctx: StageContext) -> list[GenerationCandidate]:
    local_a = (not IN_ACTIONS and ctx.config.get("local_dataset_a") is True
               and len(ctx.datasets) == 1 and ctx.datasets[0].name == "dev_A_generation.jsonl")
    if not local_a and [path.resolve() for path in ctx.datasets] != [DEMO.resolve()]:
        raise StageFailure("Generation сравнивает пары только на eval/datasets/demo_generation.jsonl.")
    eligible = []
    excluded = {}
    ctx.state["excluded"] = excluded
    for candidate in dict.fromkeys(ctx.pool()):
        ctx.use_engine(candidate.engine)
        health = ctx.stack.health("generation")
        if not health.get("llm_configured") or not candidate.model or health.get("engine") != candidate.engine:
            raise StageFailure(f"{candidate.engine}: проверьте реализацию, LLM_MODEL и подключение LLM.")
        measurement, = ctx.measure(candidate)
        if not measurement.records or measurement.get("error_rate") is None:
            raise StageFailure(f"{candidate.label}: нет результатов проверки Generation.")
        if any(r.ok and r.response.get("status") != "error" and r.response.get("model") != candidate.model
               for r in measurement.records):
            raise StageFailure(f"{candidate.label}: сервис вернул другую модель.")
        if measurement.regressions or measurement.get("error_rate") == 1:
            excluded[candidate.label] = "; ".join(measurement.regressions) or "Все запросы завершились ошибкой"
        else:
            eligible.append(candidate)

    eligible.sort(key=lambda c: _score(ctx.measured[c.label][0]), reverse=True)
    ctx.state["ranking"] = [c.label for c in eligible]
    if not eligible:
        raise StageFailure("Нет проверенных кандидатов, прошедших пороги CI. См. таблицу Generation.")
    return eligible[:min(ctx.top_n, 3)]


def summary(ctx: StageContext) -> str:
    ranking = ctx.state.get("ranking", [])
    top = set(ranking[:min(ctx.top_n, 3)])
    rows = []
    previous = None
    for place, label in enumerate([*ranking, *(k for k in ctx.measured if k not in ranking)], 1):
        m = ctx.measured[label][0]
        if label in ranking:
            score = _score(m)
            reason = "лучший результат" if previous is None else next(
                (k for k, a, b in zip(METRICS, previous, score) if a != b), "равенство, порядок конфигурации")
            previous = score
        else:
            reason = ctx.state.get("excluded", {}).get(label, "проверка не завершена")
        rows.append([place if label in ranking else "—", label, "да" if label in top else "—", len(m.records),
                     *[pct(m.get(k)) for k in METRICS[:-1]], m.fmt("latency_p95"),
                     pct(m.get("refusal_recall")), pct(m.get("false_refusal_rate")), reason])
    return (f"Выборка: {ctx.datasets[0].name}, одинаковые вопросы и готовые фрагменты. "
            "Допуск: штатные пороги и baseline CI. Порядок: " + " → ".join(QUALITY) +
            " (больше лучше), затем error_rate и latency_p95 (меньше лучше). "
            "При равенстве сохраняется порядок пула. Причина места — первый критерий отличия от предыдущей пары.\n\n"
            + table(["место", "реализация · модель", "в топе", "вопросов", *METRICS,
                     "refusal_recall", "false_refusal_rate", "основание"], rows))
