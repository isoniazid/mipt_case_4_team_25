"""Кривые запросы к /ask: 400 и JSON с error_message — не HTML и не 500."""
import pytest

from checks import error_body_problems

BAD_ASK = {
    "no_question": {"mode": "local_only"},
    "empty_question": {"question": "   "},
    "null_question": {"question": None},
    "unknown_mode": {"question": "Сколько дней отпуск?", "mode": "everything"},
    "question_not_string": {"question": ["список", "вместо строки"]},
}


@pytest.mark.parametrize("body", BAD_ASK.values(), ids=BAD_ASK.keys())
def test_ask_bad_body_is_400(api, body):
    problems = error_body_problems(api.post("/ask", body))
    assert not problems, problems


@pytest.mark.parametrize("raw", [b'{"question": "\xd0\x9e', b"not json at all", b"[1, 2, 3]"],
                         ids=["broken_json", "not_json", "json_array"])
def test_ask_malformed_json_is_400(api, raw):
    problems = error_body_problems(api.post("/ask", raw))
    assert not problems, problems


def test_ask_without_body_is_400(api):
    problems = error_body_problems(api.post("/ask"))
    assert not problems, problems


def test_ask_too_long_question_is_400(api):
    problems = error_body_problems(api.ask("отпуск " * 2000))
    assert not problems, problems
