import asyncio
import json
from contextlib import asynccontextmanager
from functools import partial

import httpx
import pytest

from app.alexr import asgi as main
from app.alexr.llm import LlmError, ProviderLimits
from conftest import FRAGMENTS
from test_default_engine import ask, reply


HttpClient = httpx.AsyncClient
BODY = {"question": "Сколько дней отпуска?", "fragments": FRAGMENTS}


def test_http_schema_matches_contract():
    """HTTP-схема — общий контракт (app/schemas.py, contracts/generation.md): /health и /generate."""
    from app.asgi import app as container_app
    from app.schemas import GenerateRequest, GenerateResponse, HealthResponse

    schema = main.app.openapi()
    assert container_app is main.app
    assert set(schema["paths"]) == {"/health", "/generate"}
    for model in (GenerateRequest, GenerateResponse, HealthResponse):
        assert model.__name__ in schema["components"]["schemas"]


def provider_reply():
    return httpx.Response(200, json={"choices": [{"message": {"content": reply()[1]}}],
                                     "usage": {"prompt_tokens": 60, "completion_tokens": 20}})


@asynccontextmanager
async def setup(monkeypatch, provider, **env):
    monkeypatch.setenv("LLM_BASE_URL", "http://mock.test/v1")
    monkeypatch.setenv("LLM_MODEL", "fixture-model")
    for key, value in env.items():
        monkeypatch.setenv(key, str(value))
    monkeypatch.setattr("app.alexr.llm.httpx.AsyncClient", partial(HttpClient, transport=httpx.MockTransport(provider)))
    async with main.lifespan(main.app), HttpClient(transport=httpx.ASGITransport(app=main.app),
                                                   base_url="http://local.test") as api:
        yield api, main.app.state.admission


async def eventually(predicate):
    async with asyncio.timeout(2):
        while not predicate():
            await asyncio.sleep(.001)


def test_concurrency_queue_overflow_and_recovery(monkeypatch):
    async def verify():
        release = asyncio.Event()
        active = peak = 0

        async def provider(_):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await release.wait()
            active -= 1
            return provider_reply()

        async with setup(monkeypatch, provider, MAX_CONCURRENT_GENERATIONS=2, MAX_QUEUE_SIZE=1) as (api, gate):
            first = [asyncio.create_task(api.post("/generate", json=BODY)) for _ in range(3)]
            await eventually(lambda: active == 2 and gate.waiting == 1)
            assert (await api.get("/health")).json()["status"] == "ok"
            rejected = await api.post("/generate", json=BODY)
            assert rejected.status_code == 200 and rejected.json()["status"] == "error"
            assert gate.rejections["queue_full"] == 1
            release.set()
            assert all(item.json()["status"] == "answered" for item in await asyncio.gather(*first))
            assert (await api.post("/generate", json=BODY)).json()["status"] == "answered"
            assert peak == 2 and gate.peak_queue == 1
            assert gate.admitted == gate.active == gate.waiting == 0
    asyncio.run(verify())


def test_queue_wait_and_request_timeout(monkeypatch):
    async def verify():
        calls = 0
        cancelled = asyncio.Event()

        async def provider(_):
            nonlocal calls
            calls += 1
            try:
                if calls == 1:
                    await asyncio.Event().wait()
                return provider_reply()
            finally:
                cancelled.set()

        async with setup(monkeypatch, provider, MAX_QUEUE_WAIT_SECONDS=.03, GENERATION_REQUEST_TIMEOUT_SEC=.3) as (api, gate):
            first = asyncio.create_task(api.post("/generate", json=BODY))
            await eventually(lambda: calls == 1)
            assert "очереди" in (await api.post("/generate", json=BODY)).json()["error_message"]
            assert gate.rejections["queue_timeout"] == 1 and calls == 1
            assert (await first).json()["status"] == "error"
            assert cancelled.is_set()
            assert (await api.post("/generate", json=BODY)).json()["status"] == "answered"
            assert gate.admitted == gate.active == gate.waiting == 0
    asyncio.run(verify())


def test_body_limit_while_streaming_and_configured_input_limits(monkeypatch):
    async def verify():
        async def provider(_):
            pytest.fail("Validation must precede the provider call")

        async def oversized():
            for _ in range(3):
                yield b" " * 128

        async with setup(monkeypatch, provider, GENERATION_MAX_BODY_BYTES=256, MAX_QUERY_LENGTH=10,
                         GENERATION_MAX_FRAGMENTS=1) as (api, gate):
            assert (await api.post("/generate", content=oversized())).status_code == 413
            assert (await api.post("/generate", json={"question": "x" * 11, "fragments": []})).status_code == 400
            fragment = {"id": 1, "source_type": "local", "doc_id": "a", "text": "x"}
            assert (await api.post("/generate", json={"question": "q", "fragments": [fragment, dict(fragment, id=2)]})).status_code == 400
            assert gate.rejections == {"invalid_request": 2, "body_limit": 1}
    asyncio.run(verify())


def test_context_budget_rejects_before_llm(client, fake_llm, monkeypatch):
    from app.alexr.default_engine import DefaultEngine

    monkeypatch.setenv("LLM_CONTEXT_TOKENS", "1000")
    monkeypatch.setattr(main.state, "engine", DefaultEngine())
    result = ask(client)
    assert result["status"] == "error" and "бюджет" in result["error_message"]
    assert not fake_llm.requests


def test_slow_body_uses_the_total_deadline(monkeypatch):
    async def verify():
        async def provider(_):
            pytest.fail("A timed-out body must not reach the provider")

        async def slow_body():
            yield b"{"
            await asyncio.Event().wait()

        async with setup(monkeypatch, provider, GENERATION_REQUEST_TIMEOUT_SEC=.04) as (api, gate):
            result = await api.post("/generate", content=slow_body())
            assert result.json()["status"] == "error" and gate.rejections["request_timeout"] == 1
            assert gate.admitted == gate.active == gate.waiting == 0
    asyncio.run(verify())


def test_breaker_opens_on_provider_failure_and_recovers(monkeypatch):
    async def verify():
        calls = 0

        async def provider(_):
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(403)
            return httpx.Response(503) if calls == 2 else provider_reply()

        async with setup(monkeypatch, provider, CIRCUIT_BREAKER_FAILURE_THRESHOLD=1,
                         CIRCUIT_BREAKER_RECOVERY_SECONDS=.08) as (api, _):
            assert (await api.post("/generate", json={})).status_code == 400
            assert "403" in (await api.post("/generate", json=BODY)).json()["error_message"]
            assert "503" in (await api.post("/generate", json=BODY)).json()["error_message"]
            assert "недоступна" in (await api.post("/generate", json=BODY)).json()["error_message"]
            assert calls == 2
            await asyncio.sleep(.09)
            assert (await api.post("/generate", json=BODY)).json()["status"] == "answered"
            assert calls == 3
    asyncio.run(verify())


def test_large_provider_response_frees_slot(monkeypatch):
    async def verify():
        calls = 0

        async def provider(_):
            nonlocal calls
            calls += 1
            return httpx.Response(200, content=b"x" * 1025) if calls == 1 else provider_reply()

        async with setup(monkeypatch, provider, LLM_MAX_RESPONSE_BYTES=1024) as (api, gate):
            assert "размера" in (await api.post("/generate", json=BODY)).json()["error_message"]
            assert (await api.post("/generate", json=BODY)).json()["status"] == "answered"
            assert gate.admitted == gate.active == gate.waiting == 0
    asyncio.run(verify())


@pytest.mark.parametrize("queued", [False, True])
def test_http_disconnect_releases_active_or_queued_slot(monkeypatch, queued):
    async def verify():
        release = asyncio.Event()
        entered = asyncio.Event()
        calls = 0

        async def provider(_):
            nonlocal calls
            calls += 1
            entered.set()
            await release.wait()
            return provider_reply()

        async with setup(monkeypatch, provider) as (api, gate):
            normal = asyncio.create_task(api.post("/generate", json=BODY)) if queued else None
            if normal:
                await entered.wait()
            receive = asyncio.Queue()
            receive.put_nowait({"type": "http.request", "body": json.dumps(BODY).encode()})
            scope = {"type": "http", "method": "POST", "path": "/generate", "root_path": "",
                     "headers": [(b"content-type", b"application/json")], "query_string": b""}

            async def no_response(_):
                pytest.fail("A disconnected client must not receive a response")

            request = asyncio.create_task(main.app(scope, receive.get, no_response))
            await eventually(lambda: gate.waiting == 1 if queued else entered.is_set())
            receive.put_nowait({"type": "http.disconnect"})
            await asyncio.wait_for(request, 2)
            assert gate.admitted == gate.active == int(queued) and gate.waiting == 0 and calls == 1
            release.set()
            if normal:
                assert (await normal).json()["status"] == "answered"
            assert (await api.post("/generate", json=BODY)).json()["status"] == "answered"
    asyncio.run(verify())


def test_exception_and_validation_do_not_log_private_data(monkeypatch, caplog):
    async def verify():
        marker = "fixture-private-content"
        calls = 0

        async def provider(_):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RuntimeError(marker)
            return provider_reply()

        async with setup(monkeypatch, provider, LLM_API_KEY="fixture-auth-token") as (api, gate):
            invalid = await api.post("/generate", json={"question": [marker], "fragments": FRAGMENTS})
            unexpected = await api.post("/generate", json=BODY)
            assert invalid.status_code == 400 and unexpected.status_code == 500
            assert marker not in invalid.text + unexpected.text + caplog.text
            assert "fixture-auth-token" not in caplog.text
            assert gate.admitted == gate.active == gate.waiting == 0
            assert (await api.post("/generate", json=BODY)).json()["status"] == "answered"
    asyncio.run(verify())


def test_model_policy_quota_and_usage(monkeypatch):
    async def verify():
        calls = []

        async def provider(request):
            calls.append(json.loads(request.content)["model"])
            return provider_reply()

        async with setup(monkeypatch, provider, LLM_REQUESTS_PER_DAY=1, LLM_ALLOWED_MODELS="chosen") as (api, _):
            assert (await api.post("/generate", json=dict(BODY, model="unapproved"))).json()["status"] == "error"
            assert (await api.post("/generate", json=dict(BODY, model="chosen"))).json()["status"] == "answered"
            assert (await api.post("/generate", json=BODY)).json()["status"] == "error"
            assert calls == ["chosen"]
            limits = main.state.engine.llm.limits
            assert (limits.prompt_tokens, limits.completion_tokens) == (60, 20)
    asyncio.run(verify())


def test_circuit_half_open_allows_one_probe_and_ignores_stale_requests(monkeypatch):
    monkeypatch.setenv("CIRCUIT_BREAKER_FAILURE_THRESHOLD", "2")
    monkeypatch.setenv("CIRCUIT_BREAKER_RECOVERY_SECONDS", "3")
    limits = ProviderLimits()
    stale = limits.start(1)
    for t in (1, 2):
        limits.finish(limits.start(t), True, t)
    limits.finish(stale, False, 3)
    with pytest.raises(LlmError, match="недоступна"):
        limits.start(4)
    probe = limits.start(5)
    assert probe[1]
    with pytest.raises(LlmError, match="недоступна"):
        limits.start(5)
    limits.finish(probe, None, 5)
    limits.finish(limits.start(5), True, 5)
    assert limits.start(8)[1]
    limits.finish((limits.epoch, True), False, 8)
    assert not limits.start(9)[1]


def test_rate_window_restores_capacity(monkeypatch):
    monkeypatch.setenv("LLM_REQUESTS_PER_MINUTE", "1")
    limits = ProviderLimits()
    limits.start(1)
    with pytest.raises(LlmError, match="квота"):
        limits.start(60)
    limits.start(61)
