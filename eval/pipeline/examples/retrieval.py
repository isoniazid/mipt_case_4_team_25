"""ПРИМЕР реализации (CI его не запускает; ваш код — в eval/pipeline/retrieval.py). Этап 1 пайплайна — отбор методов поиска. ВЛАДЕЛЕЦ: участник 1 (Иннокентий).

Пайплайн вызывает две функции:
  select_top(ctx) → список RetrievalCandidate, не больше ctx.top_n, лучшие первыми.
                    Эти методы пойдут участнику 4 для комбинаций с моделями.
  summary(ctx)    → Markdown: по каким критериям и почему выбраны именно эти. Печатается в логе и в Summary CI.

Как проверять и что считать «лучше» — решаете вы. Здесь — рабочий пример:
каждый метод из пула (секция [retrieval] в eval/ci.toml) прогоняется готовыми метриками eval/suites/retrieval/
по наборам вопросов из конфига, ранжируется по HitRate@5 → MRR@10 → Recall@5, ухудшение выбранных методов
относительно baseline валит пайплайн. Меняйте как угодно: свои метрики, свои наборы, свои критерии.

Полезное (подробно — eval/pipeline/kit.py):
  ctx.pool()                 методы-кандидаты из конфига
  ctx.measure(cand)          метрики eval/suites/retrieval/ по каждому набору вопросов → [Measurement]
  ctx.search(q, method=...)  сырой запрос /search, если считаете сами
  ctx.index(папка)           переиндексировать (например, замерить время на другом корпусе)
  ctx.state                  сохраните сюда, что понадобится в summary()
  ctx.fail("...")            провал этапа — CI будет красным

Запустить только свой этап: python eval/run_pipeline.py --stage retrieval
"""
from __future__ import annotations

from ..kit import RetrievalCandidate, StageContext, mean, pct, table

# По каким метрикам ранжируем (по убыванию важности). Значение — среднее по всем наборам вопросов.
RANKING = ["hit_rate@5", "mrr@10", "recall@5"]


def select_top(ctx: StageContext) -> list[RetrievalCandidate]:
    rows = []
    for cand in ctx.pool():
        ms = ctx.measure(cand)
        score = tuple(mean(m.get(name) for m in ms) or 0.0 for name in RANKING)
        rows.append({"cand": cand, "score": score, "measurements": ms,
                     "regressions": [f"{m.dataset}: {r}" for m in ms for r in m.regressions]})

    rows.sort(key=lambda r: r["score"], reverse=True)
    top = [r["cand"] for r in rows[:ctx.top_n]]
    for r in rows:
        if r["cand"] in top and r["regressions"]:
            ctx.fail(f"метод {r['cand'].method} хуже своего baseline: " + "; ".join(r["regressions"]))
    ctx.state["rows"] = rows
    return top


def summary(ctx: StageContext) -> str:
    rows = ctx.state.get("rows", [])
    top = {r["cand"] for r in rows[:ctx.top_n]}
    index = ctx.index_info or {}
    lines = [
        f"Ранжирование: {' → '.join(RANKING)} (среднее по наборам {', '.join(d.name for d in ctx.datasets)}). "
        f"Индексация: {index.get('documents_indexed', '—')} док. за {index.get('client_elapsed_sec', 0):.1f} с.",
        "",
        table(["метод", *RANKING, "vs baseline", "в топе"],
              [[r["cand"].method, *[pct(v) for v in r["score"]],
                "❌ " + "; ".join(r["regressions"]) if r["regressions"] else "✅",
                "✅" if r["cand"] in top else ""] for r in rows]),
    ]
    return "\n".join(lines)
