"""Проверка цитат LLM: дословная цитата одним куском или несколькими кусками по порядку (locate_quote, verify).

Фрагмент — настоящий чанк demo-корпуса (DEMO-FIN-003). Склеенные цитаты ниже — ровно то, что gpt-4.1-mini
вернула на DEMO-09 и DEMO-15: раньше они превращали верный ответ в status=error."""
import pytest

from app.alexr.default_engine import Citation, Reply, locate_quote, verify
from app.alexr.llm import LlmError

TRIP = (
    "# Положение о служебных командировках\n\n# 1. Оформление командировки\n\n"
    "Командировка оформляется приказом руководителя подразделения не позднее чем за 5 рабочих дней до выезда.\n\n"
    "# 2. Нормы возмещения расходов\n\n"
    "Суточные и предельные расходы на проживание возмещаются по следующим нормам:\n\n"
    "| Столбец 1 | Столбец 2 | Столбец 3 |\n| --- | --- | --- |\n"
    "| Направление | Суточные, руб. | Проживание, руб. в сутки |\n"
    "| Москва и Санкт-Петербург | 1000 | 7000 |\n| Другие города России | 700 | 4500 |\n"
    "| Зарубежные командировки | 2500 | 12000 |\n\n# 3. Авансовый отчёт\n\n"
    "Авансовый отчёт с подтверждающими документами сдаётся в бухгалтерию в течение 3 рабочих дней "
    "после возвращения из командировки."
)
VISIBLE = {1: (TRIP, len(TRIP))}

TABLE_QUOTE = ("Суточные и предельные расходы на проживание возмещаются по следующим нормам: "
               "Москва и Санкт-Петербург | 1000 | 7000")
SENTENCES_QUOTE = ("Командировка оформляется приказом руководителя подразделения не позднее чем за 5 рабочих дней "
                   "до выезда. Суточные и предельные расходы на проживание возмещаются по следующим нормам. "
                   "Авансовый отчёт с подтверждающими документами сдаётся в бухгалтерию в течение 3 рабочих дней "
                   "после возвращения из командировки.")


def answered(answer, quote, source_id=1):
    return Reply(status="answered", answer=answer, citations=[Citation(source_id=source_id, quote=quote)])


def test_whole_quote_is_one_excerpt():
    quote = "Москва и Санкт-Петербург | 1000 | 7000"
    assert locate_quote(quote, TRIP, len(TRIP)) == [quote]


def test_sentence_glued_with_table_row_demo_09():
    found = locate_quote(TABLE_QUOTE, TRIP, len(TRIP))
    assert found == ["Суточные и предельные расходы на проживание возмещаются по следующим нормам",
                     "Москва и Санкт-Петербург | 1000 | 7000"]
    result = verify(answered("Суточные в Москве — 1000 рублей [1].", TABLE_QUOTE), VISIBLE, "m")
    assert result.status == "answered" and result.citations == [1]


def test_sentences_from_different_sections_with_other_end_punctuation_demo_15():
    found = locate_quote(SENTENCES_QUOTE, TRIP, len(TRIP))
    assert found is not None and len(found) == 3
    result = verify(answered("Командировка оформляется приказом не позднее чем за 5 рабочих дней [1].",
                             SENTENCES_QUOTE), VISIBLE, "m")
    assert result.status == "answered"


@pytest.mark.parametrize("quote", [
    # выдуманное слово посередине
    "Суточные и предельные расходы на питание возмещаются по следующим нормам",
    # куски не по порядку
    "Авансовый отчёт с подтверждающими документами. Командировка оформляется приказом руководителя",
    # кусок из двух слов между пропусками — так можно было бы собрать любую фразу
    "Суточные и предельные расходы Москва и Санкт-Петербург | 2500 | 7000",
    "Москва и | 1000",
])
def test_fabricated_or_scattered_quote_is_rejected(quote):
    assert locate_quote(quote, TRIP, len(TRIP)) is None
    with pytest.raises(LlmError, match="Цитата LLM отсутствует"):
        verify(answered("Ответ [1].", quote), VISIBLE, "m")


def test_number_must_be_in_found_excerpts():
    with pytest.raises(LlmError, match="Числа в ответе"):
        verify(answered("Суточные в Москве — 2500 рублей [1].", TABLE_QUOTE), VISIBLE, "m")


def test_quote_beyond_visible_part_is_rejected():
    limit = TRIP.index("# 3. Авансовый отчёт")
    assert locate_quote(SENTENCES_QUOTE, TRIP, limit) is None
