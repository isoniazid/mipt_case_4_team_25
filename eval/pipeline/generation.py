"""Этап 2 пайплайна — отбор моделей LLM и реализаций generation. ВЛАДЕЛЕЦ: участник 2 (Александр).

⚠ Пока здесь NotImplementedError, CI красный: «этап generation не заполнен».

Пайплайн вызывает две функции:
  select_top(ctx) → список GenerationCandidate (реализация + модель), не больше ctx.top_n (по умолчанию 3),
                    лучшие первыми. Они пойдут участнику 4 для комбинаций с методами поиска.
  summary(ctx)    → Markdown: по каким критериям и почему выбраны именно эти. Печатается в логе и в Summary CI.

Каркас сам, без вашего участия, проверит каждого выбранного в топ: если по ctx.measure() он хуже своего baseline
или нарушает жёсткий порог (ошибки, нарушения контракта) — CI красный. Свой ctx.fail("...") — для своих проверок.

Как проверять и что считать «лучше» — решаете вы. Рабочий пример (метрики eval/suites/generation/ на вопросах
с готовым контекстом + baseline) — eval/pipeline/examples/generation.py: можно скопировать сюда и поправить.

Под рукой (подробно — eval/pipeline/kit.py и eval/README.md, раздел «Пайплайн отбора»):
  ctx.pool()                       кандидаты из секции [generation] в eval/ci.toml: каждая реализация × каждая модель
  ctx.measure(cand)                готовые метрики eval/suites/generation/ (сам переключит реализацию) → [Measurement]
  ctx.generate(q, fragments, model=..., engine=...)   сырой запрос /generate, если считаете по-своему
  ctx.use_engine("alexr")          перезапустить generation-сервис с другой реализацией
  ctx.state, ctx.warn("..."), ctx.fail("...")
  kit.table(), kit.pct(), kit.mean() — помощники для саммари

Проверить свой этап: python eval/run_pipeline.py --stage generation   (стек поднят: docker compose up -d)
"""
from __future__ import annotations

from .kit import GenerationCandidate, StageContext


def select_top(ctx: StageContext) -> list[GenerationCandidate]:
    # TODO(участник 2): проверить кандидатов из ctx.pool() и вернуть до ctx.top_n лучших, например:
    #   return [GenerationCandidate(model="openai/gpt-4.1-mini", engine="alexr", note="меньше всего ошибок")]
    raise NotImplementedError


def summary(ctx: StageContext) -> str:
    # TODO(участник 2): Markdown — что проверяли, по каким критериям выбирали, таблица результатов
    raise NotImplementedError
