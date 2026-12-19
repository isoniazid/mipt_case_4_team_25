"""Сверка ответа с эталоном (reference_answer из контрольных вопросов Dataset A) без LLM-судьи.

Грубая, но воспроизводимая оценка «по фактам»:
  numbers_recall   — доля чисел эталона (дни, суммы, даты, номера пунктов), которые есть в ответе;
  content_recall   — доля значимых слов эталона (по основе слова), которые есть в ответе.
Эти метрики не заменяют экспертную оценку 0/1/2 (её приближает `python eval/analyze.py judge`),
но быстро показывают, что ответ «не про то» или потерял ключевую цифру.
"""
import re

from evalkit import Metric, Record, SuiteResult, normalize

NAME = "reference"

_NUM = re.compile(r"\d+(?:[.,]\d+)?")
_WORD = re.compile(r"[a-zа-я0-9]+")
STOP = set("""и в во не на с со по к ко о об от до из за для при без или а но что как так же то это все его ее их
он она они мы вы ты я быть был была были есть если ли уже только также который которая которые которых
этот эта эти того тому том чем через над под между после перед более менее может могут должен должна
должны необходимо нужно случае году года лет день дня дней""".split())


def numbers(text: str) -> set[str]:
    return {n.replace(",", ".") for n in _NUM.findall(normalize(text))}


def stems(text: str) -> set[str]:
    """Основа слова = первые 5 букв: «выплачивается»/«выплата» совпадут, а предлоги и союзы отброшены."""
    return {w[:5] for w in _WORD.findall(normalize(text)) if len(w) > 3 and w not in STOP and not w.isdigit()}


def evaluate(records: list[Record]) -> SuiteResult:
    num_hit = num_total = 0
    word_sum, word_n = 0.0, 0
    failures = []
    for r in records:
        ref = r.item.get("reference_answer")
        if not ref or not r.ok or r.item.get("expected_status") == "insufficient_evidence":
            continue
        answer = r.response.get("answer", "")
        ref_nums, ans_nums = numbers(ref), numbers(answer)
        if ref_nums:
            num_total += len(ref_nums)
            num_hit += len(ref_nums & ans_nums)
            lost = sorted(ref_nums - ans_nums)
            if lost:
                failures.append(f"{r.label()} — в ответе нет чисел эталона {lost}")
        ref_words = stems(ref)
        if ref_words:
            word_n += 1
            word_sum += len(ref_words & stems(answer)) / len(ref_words)
    return SuiteResult([
        Metric("numbers_recall", None if num_total == 0 else num_hit / num_total,
               description="числа из reference_answer есть в ответе"),
        Metric("content_recall", None if word_n == 0 else word_sum / word_n, gate=False,
               description="значимые слова reference_answer есть в ответе (грубая лексическая оценка)"),
    ], failures)
