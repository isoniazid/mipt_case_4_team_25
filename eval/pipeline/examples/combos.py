"""ПРИМЕР реализации (CI его не запускает; ваш код — в eval/pipeline/combos.py). Этап 3 пайплайна — комбинации и выбор победителя. ВЛАДЕЛЕЦ: участник 4 (Егор).

На вход приходят топы этапов 1 и 2: каждый метод поиска × каждый кандидат generation. Комбинации пайплайн
собирает и подаёт сам. Пайплайн вызывает три функции:
  evaluate(combo, ctx)            → ComboResult для одной комбинации: свои тесты и метрики через весь конвейер (/ask).
                                    passed=False — комбинация провалила обязательные проверки и победить не может.
  pick_winner(results, ctx)       → ComboResult-победитель (или None — тогда пайплайн красный).
  summary(results, winner, ctx)   → Markdown: что проверяли, таблица комбинаций, почему победила эта.

Что проверять и как выбирать — решаете вы. Здесь — рабочий пример: готовые метрики
eval/suites/e2e/ по наборам из секции [combos] в eval/ci.toml; комбинация проходит, если нет нарушений
контракта, технических ошибок и ухудшений относительно baseline; победитель — лучший по доле верных статусов →
фактам в ответе → HitRate@5, при равенстве — быстрее.

Полезное (подробно — eval/pipeline/kit.py):
  ctx.measure(combo)                    метрики eval/suites/e2e/ для комбинации → [Measurement]
  ctx.ask(q, combo, mode=...)           сырой запрос /ask с этой комбинацией
  ctx.pytest(combo, "tests/integration", "-m", "combo")   свои pytest-тесты на этой комбинации:
                                        api.ask() в conftest сам подставит retriever и llm_model комбинации
  ctx.state, ctx.warn("..."), ctx.fail("...")

Запустить только свой этап (топы возьмутся из прошлого прогона или весь пул):
  python eval/run_pipeline.py --stage combos
"""
from __future__ import annotations

from ..kit import Combo, ComboResult, StageContext, mean, pct, table

# Чем больше, тем лучше — по убыванию важности (среднее по наборам вопросов)
RANKING = ["status_accuracy", "keyword_recall", "hit_rate@5"]
SHOW = ["status_accuracy", "keyword_recall", "hit_rate@5", "false_refusal_rate", "error_rate"]


def evaluate(combo: Combo, ctx: StageContext) -> ComboResult:
    ms = ctx.measure(combo)
    metrics = {name: mean(m.get(name) for m in ms) for name in SHOW}
    metrics["latency_p95"] = max((m.get("latency_p95") or 0.0 for m in ms), default=None)
    metrics["contract_violations"] = sum(m.get("contract_violations") or 0 for m in ms)

    problems = [f"{m.dataset}: {r}" for m in ms for r in m.regressions]
    if metrics["contract_violations"]:
        problems.append(f"нарушений контракта: {metrics['contract_violations']:g}")
    if metrics["error_rate"]:
        problems.append(f"технические ошибки: {pct(metrics['error_rate'])} ответов")

    # Свои тесты на этой комбинации, например:
    # if ctx.pytest(combo, "tests/integration", "-m", "combo", "-q") != 0:
    #     problems.append("не прошли тесты tests/integration -m combo")

    return ComboResult(combo=combo, metrics=metrics, passed=not problems, problems=problems, measurements=ms)


def pick_winner(results: list[ComboResult], ctx: StageContext) -> ComboResult | None:
    passed = [r for r in results if r.passed]
    if not passed:
        return None
    return max(passed, key=lambda r: (tuple(r.metrics.get(n) or 0.0 for n in RANKING), -(r.metrics.get("latency_p95") or 0.0)))


def summary(results: list[ComboResult], winner: ComboResult | None, ctx: StageContext) -> str:
    lines = [
        f"Проверки: eval/suites/e2e/ на наборах {', '.join(d.name for d in ctx.datasets)}. "
        f"Комбинация проходит, если нет нарушений контракта, технических ошибок и ухудшений к baseline. "
        f"Победитель — лучший из прошедших по {' → '.join(RANKING)}, при равенстве — быстрее.",
        "",
        table(["комбинация", *SHOW, "p95", "итог"],
              [[("🏆 " if r is winner else "") + r.combo.label, *[pct(r.metrics.get(n)) for n in SHOW],
                f"{r.metrics.get('latency_p95') or 0:.2f} с",
                "✅" if r.passed else "❌ " + "; ".join(r.problems[:3])] for r in results]),
    ]
    if winner:
        lines += ["", f"**Победитель: {winner.combo.label}**"]
    return "\n".join(lines)
