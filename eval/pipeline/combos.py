"""Этап 3 пайплайна — комбинации и выбор победителя. ВЛАДЕЛЕЦ: участник 4 (Егор).

⚠ Пока здесь NotImplementedError, CI красный: «этап комбинаций не заполнен».

На вход приходят топы этапов 1 и 2: каждый метод поиска × каждый кандидат generation — комбинации пайплайн
собирает и подаёт сам. Если этап 1 или 2 ещё не заполнен, вместо его топа приходит весь пул из eval/ci.toml.
Пайплайн вызывает три функции:
  evaluate(combo, ctx)            → ComboResult для одной комбинации: свои тесты и метрики через весь конвейер (/ask).
                                    passed=False — комбинация провалила обязательные проверки и победить не может.
  pick_winner(results, ctx)       → ComboResult-победитель (или None — тогда CI красный).
  summary(results, winner, ctx)   → Markdown: что проверяли, таблица комбинаций, почему победила эта.

Каркас сам, без вашего участия, валит CI, если: победитель не прошёл ваши проверки (passed=False), по
ctx.measure() он хуже своего baseline или нарушает жёсткий порог, или упал любой ctx.pytest().

Что проверять и как выбирать — решаете вы. Рабочий пример (метрики eval/suites/e2e/ + baseline, отсев по
нарушениям контракта и ошибкам) — eval/pipeline/examples/combos.py: можно скопировать сюда и поправить.

Под рукой (подробно — eval/pipeline/kit.py и eval/README.md, раздел «Пайплайн отбора»):
  ctx.measure(combo)                    готовые метрики eval/suites/e2e/ для комбинации → [Measurement]
  ctx.ask(q, combo, mode=...)           сырой запрос /ask с этой комбинацией
  ctx.pytest(combo, "tests/integration", "-m", "combo")   свои pytest-тесты на этой комбинации:
                                        api.ask() в conftest сам подставит retriever и llm_model комбинации
  ctx.state, ctx.warn("..."), ctx.fail("...")
  kit.table(), kit.pct(), kit.mean() — помощники для саммари

Проверить свой этап: python eval/run_pipeline.py --stage combos   (топы — из прошлого прогона или весь пул)
"""
from __future__ import annotations

from .kit import Combo, ComboResult, StageContext


def evaluate(combo: Combo, ctx: StageContext) -> ComboResult:
    # TODO(участник 4): свои проверки комбинации, например:
    #   ms = ctx.measure(combo)
    #   return ComboResult(combo, metrics={"status_accuracy": ms[0].get("status_accuracy")}, passed=...)
    raise NotImplementedError


def pick_winner(results: list[ComboResult], ctx: StageContext) -> ComboResult | None:
    # TODO(участник 4): выбрать лучшую из прошедших (r.passed) комбинаций
    raise NotImplementedError


def summary(results: list[ComboResult], winner: ComboResult | None, ctx: StageContext) -> str:
    # TODO(участник 4): Markdown — что проверяли, таблица комбинаций, почему победила эта
    raise NotImplementedError
