"""Отказы без выдумок: вопрос не по базе → insufficient_evidence, при этом retrieved всё равно есть."""
import pytest

from checks import ask_problems

OFF_TOPIC = [
    "Какой курс биткоина был вчера?",
    "Кто выиграл чемпионат мира по футболу в 2042 году?",
]


@pytest.mark.parametrize("mode", ["local_only", "local_plus_external"])
@pytest.mark.parametrize("question", OFF_TOPIC, ids=["bitcoin", "football_2042"])
def test_refuses_off_topic(api, needs_llm, question, mode):
    r = api.ask(question, mode)
    assert r.status_code == 200, r.json
    problems = ask_problems(r.json, mode)
    assert not problems, problems
    if mode == "local_plus_external" and r.json["external_source"]["status"] == "ok":
        # Википедия могла что-то найти: тогда ответ допустим, но только со ссылками
        assert r.json["status"] in ("answered", "insufficient_evidence")
    else:
        assert r.json["status"] == "insufficient_evidence", f"выдуманный ответ: {r.json['answer'][:300]}"
    assert r.json["retrieved"], "retrieved обязателен даже при отказе"


def test_demo_no_answer_questions(api, needs_llm, demo_corpus, demo_questions):
    for q in (q for q in demo_questions if q.get("expected_status") == "insufficient_evidence"):
        r = api.ask(q["question"], q.get("mode", "local_only"))
        assert r.json["status"] == "insufficient_evidence", f"{q['id']}: {r.json['answer'][:300]}"
        assert r.json["retrieved"], q["id"]
