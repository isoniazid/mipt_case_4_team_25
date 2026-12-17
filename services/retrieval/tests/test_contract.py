"""Проверки КОНТРАКТА retrieval-сервиса (contracts/retrieval.md).

Не зависят от того, какой движок внутри: должны проходить и для simple, и для вашего (RETRIEVAL_ENGINE=team).
Если тест здесь упал — gateway не сможет работать с вашим сервисом.
"""


def test_health_shape(client):
    body = client.get("/health").json()
    for key in ("status", "service", "engine", "index_ready", "documents_indexed", "chunks_indexed",
                "indexing_in_progress", "methods", "default_method", "version"):
        assert key in body, key
    assert body["status"] == "ok"
    assert body["default_method"] in body["methods"]


def test_index_response(indexed):
    assert indexed["status"] == "ok"
    assert indexed["documents_indexed"] == 3
    assert indexed["chunks_indexed"] >= 3
    assert indexed["elapsed_sec"] >= 0
    assert isinstance(indexed["issues"], list)


def test_health_after_index(client, indexed):
    body = client.get("/health").json()
    assert body["index_ready"] is True
    assert body["documents_indexed"] == indexed["documents_indexed"]


def test_search_finds_relevant_document(client, indexed):
    r = client.post("/search", json={"question": "Сколько дней длится ежегодный отпуск?", "top_k": 3})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["results"], "пустая выдача"
    assert body["results"][0]["doc_id"] == "HR-001"


def test_search_result_fields(client, indexed):
    body = client.post("/search", json={"question": "суточные Москва", "top_k": 2}).json()
    assert len(body["results"]) <= 2
    assert [r["rank"] for r in body["results"]] == list(range(1, len(body["results"]) + 1))
    for r in body["results"]:
        assert r["chunk_id"] and r["doc_id"] and r["text"]
        assert isinstance(r["score"], float)
    assert body["method"]


def test_table_content_is_searchable(client, indexed):
    body = client.post("/search", json={"question": "суточные за рубежом 2500", "top_k": 1}).json()
    assert body["results"][0]["doc_id"] == "FIN-003"


def test_every_method_works(client, indexed):
    for method in client.get("/health").json()["methods"]:
        r = client.post("/search", json={"question": "пароль", "top_k": 2, "method": method})
        assert r.status_code == 200, (method, r.text)


def test_unknown_method_is_400(client, indexed):
    r = client.post("/search", json={"question": "пароль", "method": "no-such-method"})
    assert r.status_code == 400
    assert r.json()["status"] == "error"


def test_empty_question_is_400(client, indexed):
    assert client.post("/search", json={"question": "   "}).status_code == 400
    assert client.post("/search", json={}).status_code == 400


def test_missing_data_dir_is_400(client):
    r = client.post("/index", json={"data_dir": "/definitely/not/here"})
    assert r.status_code == 400
    assert r.json()["status"] == "error"
