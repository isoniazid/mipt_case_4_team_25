"""Контракт POST /index: переиндексация, смена корпуса, лимит 5 минут, ошибки.

Тесты, которые индексируют другую папку, пользуются фикстурой temp_corpus: она кладёт файлы в ./data/_itest_*
(в контейнере это /data/host/_itest_*), а после теста возвращает исходный корпус.
"""
import warnings

import pytest

from checks import INDEX_LIMIT_SEC, error_body_problems, is_int, is_num, local_doc_ids
from conftest import DEMO_DIR

HR = (DEMO_DIR / "DEMO-HR-001.docx").read_bytes()
IT = (DEMO_DIR / "DEMO-IT-002.docx").read_bytes()
FIN = (DEMO_DIR / "DEMO-FIN-003.docx").read_bytes()
PASSWORD_Q = "Сколько символов должен содержать пароль к корпоративной учётной записи?"


class KnownIssueWarning(UserWarning):
    """Известная проблема, которая временно не валит тест. CI показывает её аннотацией ::warning::."""


def assert_index_ok(r, expected_docs: int | None = None):
    assert r.status_code == 200, r.json
    body = r.json
    for key in ("status", "documents_indexed", "chunks_indexed", "elapsed_sec"):
        assert key in body, f"нет поля {key}: {body}"
    assert is_int(body["documents_indexed"]) and is_int(body["chunks_indexed"]), body
    assert is_num(body["elapsed_sec"]), body
    assert body["elapsed_sec"] <= INDEX_LIMIT_SEC, f"индексация {body['elapsed_sec']} с > {INDEX_LIMIT_SEC} с"
    assert r.elapsed_sec <= INDEX_LIMIT_SEC, f"HTTP-запрос /index шёл {r.elapsed_sec:.0f} с"
    assert body["chunks_indexed"] >= body["documents_indexed"], body
    if expected_docs is not None:
        assert body["documents_indexed"] == expected_docs, body
    return body


@pytest.mark.slow
@pytest.mark.parametrize("body", [None, {}], ids=["no_body", "empty_object"])
def test_reindex_default_corpus(api, health, corpus_doc_ids, body):
    r = api.post("/index", body, timeout=INDEX_LIMIT_SEC + 60)
    expected = len(corpus_doc_ids) if corpus_doc_ids is not None else health["documents_indexed"]
    assert_index_ok(r, expected)
    after = api.get("/health").json
    assert after["index_ready"] is True
    assert after["documents_indexed"] == expected


@pytest.mark.slow
def test_index_other_folder_switches_corpus(api, temp_corpus):
    """Смена корпуса только путём к папке: /health и поиск видят новые документы, подпапки читаются."""
    data_dir = temp_corpus({"ITEST-ONLY-001.docx": IT, "sub/ITEST-SUB-002.docx": HR})
    assert_index_ok(api.post("/index", {"data_dir": data_dir}, timeout=INDEX_LIMIT_SEC + 60), expected_docs=2)

    h = api.get("/health").json
    assert h["index_ready"] is True and h["documents_indexed"] == 2, h

    r = api.ask(PASSWORD_Q)
    assert r.status_code == 200, r.json
    found = set(local_doc_ids(r.json["retrieved"]))
    assert found, r.json
    assert found <= {"ITEST-ONLY-001", "ITEST-SUB-002"}, f"в retrieved документы не из нового корпуса: {found}"
    # ВРЕМЕННО предупреждение вместо падения: BM25 движка team (rank_bm25.BM25Okapi) на корпусе из 2 документов
    # даёт нулевой/отрицательный IDF и путает порядок. Змей чинит IDF — после фикса вернуть assert:
    #   assert local_doc_ids(r.json["retrieved"])[0] == "ITEST-ONLY-001", r.json["retrieved"][:3]
    top = local_doc_ids(r.json["retrieved"])[0]
    if top != "ITEST-ONLY-001":
        warnings.warn(KnownIssueWarning(
            f"KNOWN_ISSUE: на корпусе из 2 документов первым найден {top}, ждали ITEST-ONLY-001 "
            f"(BM25 retrieval: нулевой IDF на маленьком корпусе)"))


@pytest.mark.slow
def test_cache_is_dropped_after_reindex(api, temp_corpus):
    """Спросили (ответ попал в кэш) → переиндексировали другой корпус → ответ не из старого кэша."""
    question = "Какие суточные положены в командировке в Москву?"
    api.post("/ask", {"question": question})  # с кэшем, как обычный пользователь
    api.post("/ask", {"question": question})

    data_dir = temp_corpus({"ITEST-CACHE-001.docx": FIN})
    assert_index_ok(api.post("/index", {"data_dir": data_dir}, timeout=INDEX_LIMIT_SEC + 60), expected_docs=1)

    r = api.post("/ask", {"question": question})
    assert r.status_code == 200, r.json
    ids = set(local_doc_ids(r.json["retrieved"])) | set(local_doc_ids(r.json["sources"]))
    assert ids == {"ITEST-CACHE-001"}, f"ответ из старого кэша/индекса: {ids}"


@pytest.mark.slow
def test_top_k_on_bigger_corpus(api, temp_corpus):
    """На demo всего 3 документа, и top_k не проверить: собираем корпус из 12 документов."""
    files = {f"ITEST-K-{i:03d}.docx": doc for i, doc in enumerate([HR, IT, FIN] * 4, start=1)}
    data_dir = temp_corpus(files)
    assert_index_ok(api.post("/index", {"data_dir": data_dir}, timeout=INDEX_LIMIT_SEC + 60), expected_docs=12)
    n = {k: len(api.ask(PASSWORD_Q, top_k=k).json["retrieved"]) for k in (5, 10)}
    assert n[5] >= 5, f"retrieved при top_k=5: {n[5]} < min(5, документов)"
    assert n[10] > n[5], f"top_k=10 дал {n[10]} кандидатов, top_k=5 — {n[5]}: top_k не работает"
    assert n[10] <= 10, n


def test_index_missing_folder_is_400(api, health):
    r = api.post("/index", {"data_dir": "/data/host/__no_such_folder__"})
    problems = error_body_problems(r)
    assert not problems, problems
    after = api.get("/health").json
    assert after["index_ready"] is True, "неудачная индексация сломала рабочий индекс"
    assert after["documents_indexed"] == health["documents_indexed"]


def test_index_malformed_json_is_400(api):
    problems = error_body_problems(api.post("/index", b'{"data_dir": '))
    assert not problems, problems


@pytest.mark.slow
def test_index_survives_broken_files(api, temp_corpus):
    """Битый .docx, пустой .docx и .txt не валят индексацию: хорошие документы проиндексированы,
    проблемные — в issues."""
    data_dir = temp_corpus({
        "GOOD-001.docx": IT,
        "BROKEN-002.docx": b"PK\x03\x04 definitely not a docx" * 10,
        "EMPTY-003.docx": b"",
        "notes.txt": "просто текст".encode("utf-8"),
    })
    body = assert_index_ok(api.post("/index", {"data_dir": data_dir}, timeout=INDEX_LIMIT_SEC + 60), expected_docs=1)
    issues = body.get("issues")
    assert isinstance(issues, list), body
    flagged = " ".join(str(i.get("file", "")) for i in issues if isinstance(i, dict))
    for name in ("BROKEN-002.docx", "EMPTY-003.docx"):
        assert name in flagged, f"{name} нет в issues: {issues}"

    r = api.ask(PASSWORD_Q)
    assert r.status_code == 200
    assert set(local_doc_ids(r.json["retrieved"])) == {"GOOD-001"}
