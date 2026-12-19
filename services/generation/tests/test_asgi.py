"""app.asgi выбирает реализацию сервиса по GENERATION_ENGINE (так стартует контейнер)."""
import importlib


def _load(monkeypatch, engine: str):
    monkeypatch.setenv("GENERATION_ENGINE", engine)
    import app.asgi as asgi
    return importlib.reload(asgi).app


def test_default_engine_is_team_service(monkeypatch):
    from app.main import app
    assert _load(monkeypatch, "default") is app


def test_alexr_engine_is_alexr_service(monkeypatch):
    from app.alexr.asgi import app
    assert _load(monkeypatch, "alexr") is app
