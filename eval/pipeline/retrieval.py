"""Этап 1 пайплайна — отбор методов поиска. ВЛАДЕЛЕЦ: участник 1 (Иннокентий).

⚠ Пока здесь NotImplementedError, CI красный: «этап retrieval не заполнен».

Пайплайн вызывает две функции:
  select_top(ctx) → список RetrievalCandidate, не больше ctx.top_n (по умолчанию 3), лучшие первыми.
                    Эти методы пойдут участнику 4 для комбинаций с моделями.
  summary(ctx)    → Markdown: по каким критериям и почему выбраны именно эти. Печатается в логе и в Summary CI.

Каркас сам, без вашего участия, проверит каждого выбранного в топ: если по ctx.measure() он хуже своего baseline
или нарушает жёсткий порог (ошибки, нарушения контракта) — CI красный. Свой ctx.fail("...") — для своих проверок.

Как проверять и что считать «лучше» — решаете вы. Рабочий пример (метрики eval/suites/retrieval/ +
baseline, ранжирование HitRate@5 → MRR@10 → Recall@5) — eval/pipeline/examples/retrieval.py:
можно скопировать сюда и поправить.

Под рукой (подробно — eval/pipeline/kit.py и eval/README.md, раздел «Пайплайн отбора»):
  ctx.pool()                 методы-кандидаты из секции [retrieval] в eval/ci.toml ("all" — все из /health)
  ctx.measure(cand)          готовые метрики eval/suites/retrieval/ по наборам вопросов → [Measurement]
                             (.metrics, .get("hit_rate@5"), .regressions — хуже baseline, .failures, .records)
  ctx.search(q, method=...)  сырой запрос /search, если считаете по-своему
  ctx.index(папка)           переиндексировать (например, замерить время на другом корпусе)
  ctx.state                  сохраните сюда, что понадобится в summary()
  ctx.warn("..."), ctx.fail("...")   предупреждение; провал этапа — CI красный
  kit.table(), kit.pct(), kit.mean() — помощники для саммари

Проверить свой этап: python eval/run_pipeline.py --stage retrieval   (стек поднят: docker compose up -d)
"""
from __future__ import annotations

from .kit import RetrievalCandidate, StageContext


def select_top(ctx: StageContext) -> list[RetrievalCandidate]:
    # TODO(участник 1): проверить методы из ctx.pool() и вернуть до ctx.top_n лучших, например:
    #   return [RetrievalCandidate("semantic", note="лучший MRR"), RetrievalCandidate("bm25", note="baseline из ТЗ")]
    raise NotImplementedError


def summary(ctx: StageContext) -> str:
    # TODO(участник 1): Markdown — что проверяли, по каким критериям выбирали, таблица результатов
    raise NotImplementedError
