"""Контракт GET /health."""
from checks import is_int


def test_health_contract_fields(api):
    r = api.get("/health")
    assert r.status_code == 200
    body = r.json
    assert isinstance(body, dict), body
    assert body.get("status") == "ok"
    assert isinstance(body.get("index_ready"), bool), body
    assert is_int(body.get("documents_indexed")), body
    assert isinstance(body.get("external_enabled"), bool), body


def test_health_index_ready_with_documents(health):
    assert health["index_ready"] is True
    assert health["documents_indexed"] > 0, "индекс готов, но документов 0 — пустой корпус?"


def test_health_is_fast(api):
    r = api.get("/health")
    assert r.elapsed_sec < 5, f"/health отвечал {r.elapsed_sec:.1f} с"
