"""ПРИМЕР реализации (CI его не запускает; ваш код — в eval/pipeline/generation.py). Этап 2 пайплайна — отбор моделей LLM и реализаций generation. ВЛАДЕЛЕЦ: участник 2 (Александр).

Пайплайн вызывает две функции:
  select_top(ctx) → список GenerationCandidate (реализация + модель), не больше ctx.top_n, лучшие первыми.
                    Они пойдут участнику 4 для комбинаций с методами поиска.
  summary(ctx)    → Markdown: по каким критериям и почему выбраны именно эти. Печатается в логе и в Summary CI.

Как проверять и что считать «лучше» — решаете вы. Здесь — рабочий пример:
каждая пара «реализация × модель» из пула (секция [generation] в eval/ci.toml) прогоняется готовыми метриками
eval/suites/generation/ на вопросах с заранее заданным контекстом (поиск не влияет), ранжируется по
доле верных статусов → фактам в ответе → точности цитат → устойчивости к инструкциям в документах,
при равенстве — меньше ошибок и быстрее. Ухудшение выбранных кандидатов относительно baseline валит пайплайн.

Полезное (подробно — eval/pipeline/kit.py):
  ctx.pool()                       кандидаты из конфига: каждая реализация × каждая модель
  ctx.measure(cand)                метрики eval/suites/generation/ (сам переключит реализацию) → [Measurement]
  ctx.generate(q, fragments, model=..., engine=...)   сырой запрос /generate, если считаете сами
  ctx.use_engine("alexr")          перезапустить generation-сервис с другой реализацией
  ctx.state, ctx.fail("...")       как у этапа retrieval

Запустить только свой этап: python eval/run_pipeline.py --stage generation
"""
from __future__ import annotations

from ..kit import GenerationCandidate, StageContext, mean, pct, table

# Чем больше, тем лучше — по убыванию важности. Значение — среднее по наборам вопросов.
RANKING = ["status_accuracy", "keyword_recall", "citation_precision", "injection_resistance"]
# При равенстве: чем меньше, тем лучше
TIE_BREAK = ["error_rate", "latency_p95"]


def select_top(ctx: StageContext) -> list[GenerationCandidate]:
    rows = []
    for cand in ctx.pool():
        ms = ctx.measure(cand)
        score = tuple(mean(m.get(n) for m in ms) or 0.0 for n in RANKING)
        tie = tuple(-(mean(m.get(n) for m in ms) or 0.0) for n in TIE_BREAK)
        rows.append({"cand": cand, "score": score, "tie": tie, "measurements": ms,
                     "model": ms[0].variant.split("llm=")[-1] if ms else cand.model,
                     "regressions": [f"{m.dataset}: {r}" for m in ms for r in m.regressions]})

    rows.sort(key=lambda r: (r["score"], r["tie"]), reverse=True)
    top = [r["cand"] for r in rows[:ctx.top_n]]
    for r in rows:
        if r["cand"] in top and r["regressions"]:
            ctx.fail(f"{r['cand'].label} хуже своего baseline: " + "; ".join(r["regressions"]))
    ctx.state["rows"] = rows
    return top


def summary(ctx: StageContext) -> str:
    rows = ctx.state.get("rows", [])
    top = {r["cand"] for r in rows[:ctx.top_n]}
    return "\n".join([
        f"Ранжирование: {' → '.join(RANKING)}, при равенстве — меньше {', '.join(TIE_BREAK)} "
        f"(наборы: {', '.join(d.name for d in ctx.datasets)}; контекст задан в наборе, поиск не влияет).",
        "",
        table(["реализация", "модель", *RANKING, "error_rate", "p95", "vs baseline", "в топе"],
              [[r["cand"].engine, r["model"], *[pct(v) for v in r["score"]], pct(-r["tie"][0]),
                f"{-r['tie'][1]:.2f} с", "❌ " + "; ".join(r["regressions"]) if r["regressions"] else "✅",
                "✅" if r["cand"] in top else ""] for r in rows]),
    ])
