"""Этап 3 пайплайна — комбинации и выбор победителя. ВЛАДЕЛЕЦ: участник 4 (Егор).

На вход приходят комбинации топов этапов 1 и 2 (метод поиска × реализация generation × модель).
Пайплайн вызывает evaluate() для каждой, затем pick_winner() и summary().

Критерий выбора — баллы организаторов из «Единого контракта проверки» (раздел 8) за контрольные вопросы:
  ответы     35   каждый ответ 0/1/2: верный статус и ключевые факты
  источники  20   нужные документы есть в sources
  поиск      15   HitRate@5 и Recall@5 по retrieved
Веса можно поменять в eval/ci.toml, секция [combos.weights]. Итог приводится к шкале 0–100.

Балл за ответ считается по разметке вопроса, без LLM-судьи: повторяемо и без лишних платных запросов.
  2 — верный статус и все ключевые факты (или верный отказ); 1 — часть фактов; 0 — остальное.
Ключевые факты — answer_must_contain. Если их в разметке нет, ответ сравнивается с reference_answer по значимым
словам: от 60% — 2 балла, от 30% — 1. Пороги сверены с LLM-судьёй на 47 ответах по Dataset A (корреляция 0,75).

Сначала качество, потом цена: если отрыв лидера меньше веса одного вопроса (price_margin), преимущество не доказано,
и из близких комбинаций побеждает та, у которой дешевле модель. Цены моделей — [combos.prices] в eval/ci.toml.
Скорость не учитывается: она зависит от сети, а контракт в пределах 60 с её не оценивает.

К выбору допускаются только комбинации без нарушений контракта, технических ошибок и ухудшений к baseline.

Проверить этап: python eval/run_pipeline.py --stage combos;  тесты: python -m pytest eval/tests
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from .kit import Combo, ComboResult, StageContext, StageFailure, mean, pct, table
from evalkit import Record, normalize  # kit добавляет eval/ в sys.path
from suites.e2e.reference import stems

WEIGHTS = {"answers": 35.0, "sources": 20.0, "retrieval": 15.0}
TITLES = {"answers": "ответы", "sources": "источники", "retrieval": "поиск"}
TOP_K = 5
SHOW_QUESTIONS = 5
INPUT_PER_OUTPUT = 10     # на один токен ответа в RAG приходится примерно 10 токенов вопроса и фрагментов
REFERENCE_FULL, REFERENCE_PART = 0.6, 0.3   # доля слов эталона для 2 и 1 балла

_CITATION = re.compile(r"\[\d+\]")
_THOUSANDS = re.compile(r"(?<=\d)[ \u00a0\u202f](?=\d{3}(?!\d))")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
# Числа словами: «в течение двух дней» = «2 дня». «Один» не переводим: «один из», «один на один» — не число
_NUMERALS = {form: str(value) for value, forms in {
    2: "два две двух двум двумя", 3: "три трех трем тремя", 4: "четыре четырех четырем четырьмя", 5: "пять пяти пятью",
    6: "шесть шести шестью", 7: "семь семи семью", 8: "восемь восьми восемью", 9: "девять девяти девятью",
    10: "десять десяти десятью", 12: "двенадцать двенадцати", 14: "четырнадцать четырнадцати",
    15: "пятнадцать пятнадцати", 20: "двадцать двадцати", 30: "тридцать тридцати",
}.items() for form in forms.split()}
_NUMERAL = re.compile(r"\b(?:" + "|".join(_NUMERALS) + r")\b")


# ------------------------------------------------------------------ оценка одного вопроса

@dataclass(frozen=True)
class Grade:
    """Оценка одного ответа. None — для этого вопроса показатель не считается (например, источники у отказа)."""
    dataset: str
    id: str
    question: str
    answers: float                 # 0 | 1 | 2
    sources: float | None          # 0..1
    retrieval: float | None        # 0..1
    reason: str = ""               # что не так (пусто — всё хорошо)
    checked: bool = True           # False — в разметке нет ни фактов, ни эталона, ответ засчитан по статусу

    @property
    def key(self) -> tuple[str, str]:
        return self.dataset, self.id


def _clean(text: str) -> str:
    """Без ссылок [1] и пробелов внутри чисел: «150 000» → «150000»; «семь» → «7»."""
    text = _THOUSANDS.sub("", _CITATION.sub(" ", normalize(text)))
    return _NUMERAL.sub(lambda m: _NUMERALS[m.group()], text)


def _numbers(text: str) -> set[str]:
    return {n.replace(",", ".") for n in _NUMBER.findall(_clean(text))}


def _has_fact(fact: str, answer: str) -> bool:
    """Число ищем как отдельное число: факт «3» не должен находиться в «30» или в ссылке [3]."""
    fact = _clean(fact).strip()
    if _NUMBER.fullmatch(fact):
        return fact.replace(",", ".") in _numbers(answer)
    return fact in _clean(answer)


def _key_words(text: str) -> set[str]:
    """Значимые слова (по основе) и числа — для сравнения с эталонным ответом."""
    return stems(_clean(text)) | _numbers(text)


def _answer_points(item: dict, answer: str) -> tuple[int, str, bool]:
    """→ (балл 0/1/2, что не так, было ли с чем сверить) для ответа, который и должен был быть дан."""
    facts = item.get("answer_must_contain") or []
    if facts:
        lost = [f for f in facts if not _has_fact(f, answer)]
        if not lost:
            return 2, "", True
        return int(len(lost) < len(facts)), "нет фактов: " + ", ".join(lost), True
    reference = _key_words(item.get("reference_answer") or "")
    if reference:
        share = len(reference & _key_words(answer)) / len(reference)
        points = 2 if share >= REFERENCE_FULL else 1 if share >= REFERENCE_PART else 0
        return points, "" if points == 2 else f"мало общего с эталоном: {share:.0%} слов", True
    return 2, "", False


def grade(record: Record, dataset: str = "") -> Grade:
    item, resp = record.item, record.response or {}
    expected = set(item.get("expected_doc_ids") or [])
    none_or_zero = 0.0 if expected else None

    def result(answers, sources, retrieval, reason="", checked=True) -> Grade:
        return Grade(dataset, str(item.get("id", "?")), str(item.get("question", "")),
                     float(answers), sources, retrieval, reason, checked)

    status = resp.get("status")
    if not record.ok or status not in ("answered", "insufficient_evidence"):
        return result(0, none_or_zero, none_or_zero, "технический сбой")

    if item.get("expected_status") == "insufficient_evidence":
        refused = status == "insufficient_evidence"
        return result(2 if refused else 0, None, None, "" if refused else "ответ вместо отказа")

    retrieval = None
    if expected:
        found = len(expected & set(record.local_retrieved[:TOP_K])) / len(expected)
        retrieval = ((found > 0) + found) / 2        # среднее HitRate@5 и Recall@5 этого вопроса
    if status == "insufficient_evidence":
        return result(0, none_or_zero, retrieval,
                      "отказ, документ не найден" if retrieval == 0 else "отказ вместо ответа")

    sources = len(expected & set(record.source_doc_ids)) / len(expected) if expected else None
    answers, reason, checked = _answer_points(item, resp.get("answer") or "")
    if retrieval == 0:
        reason = "нужный документ не найден"
    elif reason:
        pass
    elif sources is not None and sources < 1:
        reason = "в источниках не все нужные документы"
    elif retrieval is not None and retrieval < 1:
        reason = "найдены не все нужные документы"
    return result(answers, sources, retrieval, reason, checked)


# ------------------------------------------------------------------ итоговый балл

def _weights(ctx: StageContext) -> dict[str, float]:
    custom = ctx.config.get("weights") or {}
    if not isinstance(custom, dict) or set(custom) - set(WEIGHTS):
        raise StageFailure(f"[combos.weights]: допустимы только ключи {', '.join(WEIGHTS)}")
    weights = {**WEIGHTS, **custom}
    if not all(_is_number(w) for w in weights.values()) or not sum(weights.values()):
        raise StageFailure("[combos.weights]: веса — числа не меньше 0, хотя бы один больше 0")
    return weights


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0


def _price(ctx: StageContext, model: str | None) -> float | None:
    """Средняя цена 1 млн токенов модели, $ (None — в [combos.prices] её нет)."""
    prices = ctx.config.get("prices") or {}
    if not isinstance(prices, dict):
        raise StageFailure("[combos.prices]: нужны строки вида \"модель\" = { input = 0.4, output = 1.6 }")
    entry = prices.get(model)
    if entry is None:
        return None
    if not isinstance(entry, dict) or not _is_number(entry.get("input")) or not _is_number(entry.get("output")):
        raise StageFailure(f"[combos.prices]: у «{model}» нужны input и output — цена 1 млн токенов, число не меньше 0")
    return (INPUT_PER_OUTPUT * entry["input"] + entry["output"]) / (INPUT_PER_OUTPUT + 1)


def _margin(ctx: StageContext, best: ComboResult) -> float:
    """Отрыв в баллах, до которого комбинации считаются равными по качеству."""
    questions = ctx.config.get("price_margin", 1)
    if not _is_number(questions):
        raise StageFailure("[combos] price_margin: число вопросов, не меньше 0")
    return questions * 100 / len(best.data["grades"])


def score(grades: list[Grade], weights: dict[str, float]) -> dict[str, float | None]:
    """Доли 0..1 по каждому критерию и итог 0..100. Критерий без размеченных вопросов в итог не входит."""
    parts = {"answers": mean(g.answers / 2 for g in grades), "sources": mean(g.sources for g in grades),
             "retrieval": mean(g.retrieval for g in grades)}
    used = {n: weights[n] for n, v in parts.items() if v is not None and weights[n]}
    total = sum(used.values())
    parts["score"] = 100 * sum(parts[n] * w for n, w in used.items()) / total if total else None
    return parts


def evaluate(combo: Combo, ctx: StageContext) -> ComboResult:
    weights = _weights(ctx)
    ms = ctx.measure(combo)
    grades = [grade(r, m.dataset) for m in ms for r in m.records]
    metrics = score(grades, weights)
    metrics["status_accuracy"] = mean(m.get("status_accuracy") for m in ms)
    metrics["mrr@5"] = mean(m.get("mrr@5") for m in ms)
    metrics["latency_p95"] = max((m.get("latency_p95") or 0.0 for m in ms), default=None)
    # Модель по умолчанию в комбинации не названа — её имя есть в метке замера
    model = combo.generation.model or (ms[0].variant.rpartition("llm=")[2] if ms else None)
    metrics["price"] = _price(ctx, model)

    # В regressions попадают и ухудшения к baseline, и жёсткие пороги: ошибки, нарушения контракта, время > 60 с
    problems = [f"{m.dataset}: {r}" for m in ms for r in m.regressions]
    if metrics["score"] is None:
        problems.append("нет ни одного оценённого вопроса")
    if any("llm=extractive" in m.variant for m in ms):
        ctx.warn(f"{combo.label}: LLM не подключена, оценены найденные фрагменты, а не ответы модели")

    return ComboResult(combo=combo, metrics=metrics, passed=not problems, problems=problems, measurements=ms,
                       data={"grades": grades, "no_baseline": [m.dataset for m in ms if not m.baseline]})


# ------------------------------------------------------------------ выбор победителя

def _rank_key(r: ComboResult) -> tuple[float, float]:
    """Качество, больше — лучше: итоговый балл → MRR@5. При равенстве остаётся порядок этапов 1 и 2 (лучшие первыми)."""
    return round(r.metrics.get("score") or 0.0, 6), round(r.metrics.get("mrr@5") or 0.0, 6)


def pick_winner(results: list[ComboResult], ctx: StageContext) -> ComboResult | None:
    passed = [r for r in results if r.passed]
    if not passed:
        return None
    best = max(passed, key=_rank_key)
    margin = _margin(ctx, best)
    close = [r for r in passed if r is best or best.metrics["score"] - r.metrics["score"] < max(margin, 1e-6)]
    unpriced = sorted({r.combo.generation.label for r in close if r.metrics["price"] is None})
    if unpriced:
        if len({r.combo.generation for r in close}) > 1:
            ctx.warn(f"цена не учтена, выбор только по качеству: в [combos.prices] нет {', '.join(unpriced)}")
        return best
    cheapest = min(r.metrics["price"] for r in close)
    return max((r for r in close if r.metrics["price"] == cheapest), key=_rank_key)


# ------------------------------------------------------------------ саммари

def _points(v: float | None) -> str:
    return "—" if v is None else f"{v:.1f}"


def _cell(text: str) -> str:
    """Текст для ячейки Markdown-таблицы."""
    return " ".join(str(text).split()).replace("|", "\\|")


def _short(text: str, n: int = 90) -> str:
    text = _cell(text)
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def _against(winner: ComboResult, other: ComboResult) -> list[str]:
    """Чем победитель отличается от ближайшей по баллам комбинации: критерии, вопросы, цена."""
    gap = winner.metrics["score"] - other.metrics["score"]
    one_question = 100 / len(winner.data["grades"])
    ours, theirs_price = winner.metrics["price"], other.metrics["price"]
    cheaper = ours is not None and theirs_price is not None and ours < theirs_price
    lines = [f"- Ближайшая по баллам — `{other.combo.label}`: {_points(other.metrics['score'])}, "
             + ("баллы равны." if abs(gap) < 1e-6 else f"разница {'+' if gap > 0 else '−'}{_points(abs(gap))}.")]
    if cheaper:
        lines.append(f"- Модель победителя дешевле: ${ours:.2f} против ${theirs_price:.2f} за 1 млн токенов"
                     + (f", в {theirs_price / ours:.1f} раза." if ours else "."))
    diffs = []
    for name in WEIGHTS:
        a, b = winner.metrics[name], other.metrics[name]
        if a is not None and b is not None and abs(a - b) > 1e-9:
            diffs.append(f"{TITLES[name]} {'+' if a > b else '−'}{abs(a - b) * 100:.1f} п. п.")
    if diffs:
        lines.append(f"- Победитель относительно неё: {', '.join(diffs)}")
    theirs = {g.key: g for g in other.data["grades"]}
    pairs = [(g, theirs[g.key]) for g in winner.data["grades"] if g.key in theirs]
    better = [a.id for a, b in pairs if a.answers > b.answers]
    worse = [a.id for a, b in pairs if a.answers < b.answers]
    if better or worse:
        lines.append(f"- Ответы лучше в вопросах: {', '.join(better) or 'нет'}; хуже: {', '.join(worse) or 'нет'}.")
    if cheaper and gap < 1e-6:          # без цены победила бы другая или решал бы порядок
        lines.append("- По качеству разница не доказана, поэтому решила цена.")
    elif abs(gap) < 1e-6:
        lines.append("- Выбор сделан по MRR@5, а если равен и он — по порядку топов этапов 1 и 2.")
    elif gap < one_question:
        lines.append(f"- ⚠ Отрыв меньше веса одного вопроса ({_points(one_question)}): преимущество не доказано.")
    return lines


def _row(r: ComboResult, place: str) -> list[str]:
    m = r.metrics
    allowed = "❌" if not r.passed else "✅ (нет baseline)" if r.data.get("no_baseline") else "✅"
    return [place, f"`{_cell(r.combo.label)}`", f"**{_points(m.get('score'))}**",
            "—" if m.get("answers") is None else f"{m['answers'] * 2:.2f} из 2",
            pct(m.get("sources")), pct(m.get("retrieval")), pct(m.get("status_accuracy")),
            "—" if m.get("latency_p95") is None else f"{m['latency_p95']:.2f} с",
            "—" if m.get("price") is None else f"${m['price']:.2f}", allowed]


def summary(results: list[ComboResult], winner: ComboResult | None, ctx: StageContext) -> str:
    weights = _weights(ctx)
    # Победитель первым, даже если по баллам чуть впереди другая, но более дорогая комбинация
    passed = sorted((r for r in results if r.passed), key=lambda r: (r is winner, _rank_key(r)), reverse=True)
    rejected = sorted((r for r in results if not r.passed), key=_rank_key, reverse=True)
    questions = max((len(r.data.get("grades", [])) for r in results), default=0)
    rows = [_row(r, f"🏆 {i}" if r is winner else str(i)) for i, r in enumerate(passed, 1)]
    rows += [_row(r, "—") for r in rejected]

    lines = ["### Как выбирали", "",
             f"Вопросов: {questions}, через `/ask` ({', '.join(d.name for d in ctx.datasets)}). "
             "Итог — баллы организаторов за контрольные вопросы, приведённые к 100; веса: "
             + ", ".join(f"{TITLES[n]} {w:g}" for n, w in weights.items()) + ".",
             "Если отрыв меньше веса одного вопроса, побеждает комбинация с более дешёвой моделью."
             if ctx.config.get("price_margin", 1) == 1 else
             f"Комбинации с отрывом меньше {ctx.config['price_margin']:g} вопр. считаются равными, из них побеждает дешёвая.",
             "Не допускаются комбинации с нарушением контракта, техническими ошибками или ухудшением к baseline.",
             "", "### Сравнение комбинаций", "",
             table(["место", "комбинация", "итог", "ответы", "источники", "поиск", "верный статус", "p95", "цена 1 млн", "допуск"], rows)]
    if rejected:
        lines += ["", "### Не допущены", ""]
        lines += [f"- `{r.combo.label}`: {'; '.join(r.problems) or 'причина не указана'}" for r in rejected]
    if winner is None:
        return "\n".join(lines + ["", "**Победителя нет: ни одна комбинация не прошла обязательные проверки.**"])

    lines += ["", "### Почему эта комбинация", "",
              f"**{winner.combo.label}** — {_points(winner.metrics['score'])} из 100.", ""]
    others = [r for r in passed if r is not winner]
    lines += _against(winner, others[0]) if others else ["- Сравнить не с чем: другие комбинации не допущены или их нет."]

    grades = winner.data["grades"]
    weak = sorted((g for g in grades if g.reason), key=lambda g: g.answers)
    lines += ["", "### Слабые места победителя", ""]
    if weak:
        causes = Counter(g.reason.split(":")[0] for g in weak)
        lines += ["; ".join(f"{cause} — {n}" for cause, n in causes.most_common()) + ".", "",
                  table(["вопрос", "балл", "что не так"],
                        [[f"{g.id}: {_short(g.question)}", f"{g.answers:g} из 2", _cell(g.reason)]
                         for g in weak[:SHOW_QUESTIONS]])]
        if len(weak) > SHOW_QUESTIONS:
            lines += ["", f"И ещё {len(weak) - SHOW_QUESTIONS}."]
    else:
        lines.append("На этих вопросах замечаний нет. На других документах они могут появиться.")
    unchecked = [g.id for g in grades if not g.checked]
    if unchecked:
        lines += ["", f"Засчитаны только по статусу, в разметке нет ни фактов, ни эталона: {', '.join(unchecked)}."]
    return "\n".join(lines)
