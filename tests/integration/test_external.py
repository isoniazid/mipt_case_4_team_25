"""Внешний источник (Википедия) и устойчивость к его сбою.

Обычный прогон (внешний источник жив) — test_external_live_*.
Сценарий сбоя — тесты с маркером external_failure: CI перезапускает gateway с EXTERNAL_BASE_URL=http://127.0.0.1:1
и запускает их с EXPECT_EXTERNAL=unavailable. Локально и для EXTERNAL_ENABLED=false — см. README.md.
"""
import os

import pytest

from checks import ASK_LIMIT_SEC, ask_problems

QUESTIONS = [
    "Сколько календарных дней длится ежегодный основной оплачиваемый отпуск?",
    "Что такое служебная командировка?",
]


@pytest.fixture
def external_live(health):
    if os.environ.get("EXPECT_EXTERNAL"):
        pytest.skip("идёт сценарий сбоя внешнего источника (EXPECT_EXTERNAL)")
    if not health.get("external_enabled"):
        pytest.skip("внешний источник выключен (EXTERNAL_ENABLED=false)")
    if os.environ.get("RAG_NO_INTERNET"):
        pytest.skip("RAG_NO_INTERNET: нет доступа к Википедии")


def test_external_live_returns_external_candidates(api, external_live):
    r = api.ask("Что такое служебная командировка?", "local_plus_external")
    assert r.status_code == 200, r.json
    problems = ask_problems(r.json, "local_plus_external")
    assert not problems, problems
    ext = r.json["external_source"]
    assert ext["status"] == "ok", f"Википедия недоступна? {ext}"
    external = [x for x in r.json["retrieved"] if x["source_type"] == "external"]
    assert external, "status=ok, но во retrieved нет source_type=external"
    assert all(x.get("url", "").startswith("http") for x in external), external
    # used=true в gateway значит «внешние фрагменты ушли в контекст генерации», а не «процитированы в sources»
    assert ext["used"] is True, ext


@pytest.mark.external_failure
@pytest.mark.parametrize("question", QUESTIONS, ids=["vacation", "business_trip"])
def test_external_down_keeps_local_answer(api, expected_external_status, question):
    """Внешний источник лежит/выключен: HTTP 200, ответ из локальной базы, честный статус внешнего источника."""
    r = api.ask(question, "local_plus_external")
    assert r.status_code == 200, r.json
    problems = ask_problems(r.json, "local_plus_external")
    assert not problems, problems
    assert r.json["status"] in ("answered", "insufficient_evidence"), \
        f"сбой внешнего источника уронил ответ: {r.json.get('error_message')}"
    ext = r.json["external_source"]
    assert ext["status"] == expected_external_status, ext
    assert ext["used"] is False, ext
    assert all(x["source_type"] == "local" for x in r.json["retrieved"] + r.json["sources"])
    assert r.json["retrieved"], "retrieved обязателен"
    assert r.elapsed_sec <= ASK_LIMIT_SEC


@pytest.mark.external_failure
def test_external_down_answers_from_local_base(api, expected_external_status, demo_corpus):
    r = api.ask(QUESTIONS[0], "local_plus_external")
    assert r.json["status"] == "answered", r.json
    assert "DEMO-HR-001" in [s["doc_id"] for s in r.json["sources"]]


@pytest.mark.external_failure
def test_external_down_local_only_unaffected(api, expected_external_status):
    r = api.ask(QUESTIONS[0], "local_only")
    assert r.status_code == 200
    assert not ask_problems(r.json, "local_only")
    assert r.json["status"] != "error"


@pytest.mark.external_failure
def test_health_reports_external_disabled(api, expected_external_status):
    if expected_external_status != "disabled":
        pytest.skip("только для EXTERNAL_ENABLED=false")
    assert api.get("/health").json["external_enabled"] is False
