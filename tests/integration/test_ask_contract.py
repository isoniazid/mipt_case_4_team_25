"""Контракт POST /ask: форма ответа в обоих режимах, правило doc_id, top_k, режим по умолчанию, время."""
import pytest

from checks import ASK_LIMIT_SEC, ask_problems, local_doc_ids

MODES = ["local_only", "local_plus_external"]
VACATION_Q = "Сколько календарных дней длится ежегодный основной оплачиваемый отпуск?"


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("question", [VACATION_Q, "Какой курс биткоина был вчера?"], ids=["in_base", "off_topic"])
def test_ask_shape(api, health, mode, question):
    """Поля и типы по контракту — на вопросе по базе и на вопросе не по базе (там тоже retrieved обязателен)."""
    r = api.ask(question, mode)
    assert r.status_code == 200, r.json
    problems = ask_problems(r.json, mode)
    assert not problems, problems
    assert r.json["status"] != "error", f"технический сбой на обычном вопросе: {r.json.get('error_message')}"
    local = [x for x in r.json["retrieved"] if x["source_type"] == "local"]
    need = min(5, health["documents_indexed"])
    assert len(local) >= need, f"локальных кандидатов {len(local)} < min(5, документов)={need}"
    assert r.elapsed_sec <= ASK_LIMIT_SEC, f"/ask шёл {r.elapsed_sec:.1f} с"


def test_default_mode_is_local_only(api):
    r = api.post("/ask", {"question": VACATION_Q, "no_cache": True})
    assert r.status_code == 200, r.json
    problems = ask_problems(r.json, "local_only")
    assert not problems, problems
    assert r.json["external_source"]["used"] is False


def test_top_k_controls_retrieved(api, health):
    r5 = api.ask(VACATION_Q, top_k=5)
    r10 = api.ask(VACATION_Q, top_k=10)
    assert r5.status_code == r10.status_code == 200
    n5, n10 = len(r5.json["retrieved"]), len(r10.json["retrieved"])
    docs = health["documents_indexed"]
    assert n10 <= 10, f"top_k=10, а кандидатов {n10}"
    assert n5 >= min(5, docs) and n10 >= min(10, docs), (n5, n10, docs)
    if docs > 5:  # в retrieved по одному кандидату на документ: на demo (3 документа) разницы не будет
        assert n10 > n5, f"top_k=10 дал {n10} кандидатов, top_k=5 — {n5}: top_k не работает"


def test_demo_questions_contract_and_doc_ids(api, demo_corpus, demo_questions, corpus_doc_ids):
    """Все вопросы demo-датасета: контракт, время, doc_id только из корпуса, нужный документ в top-5."""
    failures = []
    for q in demo_questions:
        mode = q.get("mode", "local_only")
        r = api.ask(q["question"], mode)
        label = f"{q['id']} ({mode})"
        if r.status_code != 200:
            failures.append(f"{label}: HTTP {r.status_code} {r.json}")
            continue
        failures += [f"{label}: {p}" for p in ask_problems(r.json, mode)]
        if r.json["status"] == "error":
            failures.append(f"{label}: status=error ({r.json.get('error_message')})")
        if r.elapsed_sec > ASK_LIMIT_SEC:
            failures.append(f"{label}: {r.elapsed_sec:.1f} с > {ASK_LIMIT_SEC} с")
        ids = local_doc_ids(r.json["retrieved"]) + local_doc_ids(r.json["sources"])
        unknown = set(ids) - corpus_doc_ids
        if unknown:
            failures.append(f"{label}: doc_id не из корпуса {sorted(unknown)}")
        expected = set(q.get("expected_doc_ids") or [])
        if expected and not expected & set(local_doc_ids(r.json["retrieved"])[:5]):
            failures.append(f"{label}: в top-5 нет {sorted(expected)}")
    assert not failures, "\n".join(failures)


def test_answered_cites_expected_document(api, demo_corpus):
    r = api.ask(VACATION_Q)
    assert r.json["status"] == "answered", r.json
    assert "DEMO-HR-001" in local_doc_ids(r.json["sources"]), r.json["sources"]
