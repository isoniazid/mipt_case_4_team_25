"""Проверки КОНТРАКТА generation-сервиса (contracts/generation.md).
Должны проходить для любого движка: если упали — gateway не сможет работать с вашим сервисом."""
from conftest import FRAGMENTS


def test_health_shape(client):
    body = client.get("/health").json()
    for key in ("status", "service", "engine", "llm_configured", "model", "version"):
        assert key in body, key
    assert body["status"] == "ok"


def test_generate_shape(client):
    r = client.post("/generate", json={"question": "Сколько дней отпуска?", "fragments": FRAGMENTS})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] in ("answered", "insufficient_evidence", "error")
    assert isinstance(body["answer"], str)
    assert all(c in {1, 2, 3} for c in body["citations"])
    assert "elapsed_ms" in body


def test_no_fragments_means_insufficient_evidence(client):
    body = client.post("/generate", json={"question": "Сколько дней отпуска?", "fragments": []}).json()
    assert body["status"] == "insufficient_evidence"
    assert body["citations"] == []


def test_validation_errors_are_400(client):
    assert client.post("/generate", json={"question": "  ", "fragments": []}).status_code == 400
    assert client.post("/generate", json={"fragments": []}).status_code == 400
    dup = [FRAGMENTS[0], dict(FRAGMENTS[1], id=1)]
    assert client.post("/generate", json={"question": "q", "fragments": dup}).status_code == 400
