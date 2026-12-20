import json
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main as default
from app.alexr import asgi as alexr
from app.alexr.default_engine import DefaultEngine as AlexrEngine
from app.default_engine import DefaultEngine as TeamEngine
from app.llm import LlmClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "eval"))
import run_pipeline as runner
from pipeline import generation, kit


TEAM_CHAT = LlmClient.chat


@pytest.fixture
def stack(monkeypatch, client, fake_llm):
    """Настоящие /generate обоих движков; только LLM, Compose и часы заменены."""
    monkeypatch.setattr(LlmClient, "chat", lambda *args: "НЕДОСТАТОЧНО_ДАННЫХ")
    monkeypatch.setattr(kit.Stack, "use_engine", lambda self, engine: setattr(self, "engine", engine))
    stack = kit.Stack({"generation": "generation"}, kit.ROOT / "data/demo", [], None, False)
    stack.engine = "default"
    requests = {"default": [], "alexr": []}
    with TestClient(default.app) as team:
        def call(base, method, path, body=None, timeout=None):
            service = client if stack.engine == "alexr" else team
            if method == "GET":
                return 200, service.get(path).json(), 0.01
            requests[stack.engine].append(body)
            response = service.post(path, json=body)
            return response.status_code, response.json(), 0.25
        monkeypatch.setattr(kit.rv, "call", call)
        yield stack, fake_llm, requests


def context(stack, engines, models=()):
    return kit.StageContext("generation", stack, {"datasets": [str(generation.DEMO)],
                            "engines": engines, "models": list(models)}, 3)


NO = json.dumps({"status": "insufficient_evidence", "answer": "", "citations": []})


def test_demo_ranking_and_handoff(stack, monkeypatch, tmp_path):
    service, llm, sent = stack
    cases = kit.rv.load_dataset(generation.DEMO, None)
    quote = "28 календарных дней"
    answer = json.dumps({"status": "answered", "answer": quote,
                         "citations": [{"source_id": 1, "quote": quote}]})
    llm.replies = [(200, answer)] + [(200, NO)] * (len(cases) - 1)
    config = runner.load_config(kit.EVAL / "ci.toml")
    config["generation"]["models"] = []
    monkeypatch.setattr(runner, "load_config", lambda _: config)
    monkeypatch.setattr(runner, "Stack", lambda *args: service)
    wait = service.wait
    monkeypatch.setattr(service, "wait", lambda name, sec: {} if name == "e2e" else wait(name, sec))
    monkeypatch.setattr(sys, "argv", ["run_pipeline.py", "--stage", "generation", "--out-dir", str(tmp_path)])
    step_summary = tmp_path / "github-summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(step_summary))
    assert runner.main() == 0
    assert sent["default"] == sent["alexr"]
    assert len(sent["alexr"]) == len(cases) == len(llm.requests)
    assert all(body["fragments"] == case["fragments"] for body, case in zip(sent["alexr"], cases))
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    top = runner.previous_top(tmp_path, "generation", [])
    assert [c.engine for c in top] == ["alexr", "default"]
    assert kit.Combo(kit.RetrievalCandidate("bm25"), top[0]).as_dict() == {
        "retriever": "bm25", "engine": "alexr", "llm_model": "fake-model"}
    report = (tmp_path / "pipeline-report.md").read_text(encoding="utf-8")
    assert str(len(cases)) in report and cases[0]["question"] not in report
    assert "status_accuracy" in report and "100.0%" in report and "| в топе |" in report
    assert step_summary.read_text(encoding="utf-8").strip() == report.strip()
    assert not json.loads((tmp_path / "pipeline.json").read_text(encoding="utf-8"))["failed"]


def test_timeout_and_ci_gates(stack, monkeypatch):
    service, _, _ = stack
    service.limit = 2
    call = kit.rv.call
    def timeout(base, method, path, body=None, **kw):
        if body and body["model"] == "timeout":
            raise TimeoutError("mock timeout")
        return call(base, method, path, body, **kw)
    monkeypatch.setattr(kit.rv, "call", timeout)
    ctx = context(service, ["default"], ["timeout", "working"])
    top = generation.select_top(ctx)
    assert [c.model for c in top] == ["working"]
    assert ctx.measured["default · timeout"][0].get("error_rate") == 1
    assert "100.0%" in generation.summary(ctx)
    with pytest.raises(kit.StageFailure, match="Нет проверенных"):
        generation.select_top(context(service, ["default"], ["timeout"]))


def test_dataset_a_rejected_before_llm(stack):
    service, _, sent = stack
    ctx = context(service, ["default"])
    ctx.datasets = [kit.EVAL / "datasets/dev_A.jsonl"]
    with pytest.raises(kit.StageFailure, match="demo_generation"):
        generation.select_top(ctx)
    assert not any(sent.values())

def test_tied_pool_capped_at_three(stack):
    service, _, _ = stack
    service.limit = 1
    ctx = context(service, ["default"], ["one", "two", "three", "four"])
    ctx.top_n = 5
    assert [c.model for c in generation.select_top(ctx)] == ["one", "two", "three"]
    assert len(ctx.measured) == 4


def test_quality_precedes_latency(stack, monkeypatch):
    service, _, _ = stack
    service.limit = 1
    call = kit.rv.call

    def different_latency(base, method, path, body=None, **kw):
        code, result, latency = call(base, method, path, body, **kw)
        if body and body["model"] == "fast":
            latency = 0.01
        return code, result, latency

    def mock_chat(self, system, user, model):
        return "28 календарных дней [1]" if model == "correct" else "НЕДОСТАТОЧНО_ДАННЫХ"

    monkeypatch.setattr(kit.rv, "call", different_latency)
    monkeypatch.setattr(LlmClient, "chat", mock_chat)
    ctx = context(service, ["default"], ["slow", "fast", "correct"])
    assert [c.model for c in generation.select_top(ctx)] == ["correct", "fast", "slow"]
    report = generation.summary(ctx)
    assert "status_accuracy" in report and "latency_p95" in report


def test_proxyapi_ci_matrix_uses_model_specific_requests(stack, monkeypatch):
    service, llm, _ = stack
    service.limit = 1
    config = runner.load_config(kit.EVAL / "ci.toml")["generation"]
    models = config["models"]
    base = "https://api.proxyapi.ru/v1"
    monkeypatch.setenv("LLM_BASE_URL", base)
    monkeypatch.setenv("LLM_MODEL", "openai/gpt-4.1-mini")
    monkeypatch.setenv("LLM_API_KEY", "fixture-only")
    monkeypatch.setenv("LLM_ALLOWED_MODELS", ",".join(models))
    monkeypatch.setattr(default.state, "engine", TeamEngine())
    monkeypatch.setattr(alexr.state, "engine", AlexrEngine())
    monkeypatch.setattr(LlmClient, "chat", TEAM_CHAT)
    sync_requests = []

    def proxy_post(url, *, json, headers, timeout):
        assert url == base + "/chat/completions"
        assert headers["Authorization"] == "Bearer fixture-only"
        sync_requests.append(json)
        return httpx.Response(200, json={"choices": [{"message": {"content": "28 календарных дней [1]"}}]})

    monkeypatch.setattr(httpx, "post", proxy_post)
    llm.replies = [(200, json.dumps({"status": "answered", "answer": "28 календарных дней",
                                    "citations": [{"source_id": 1, "quote": "28 календарных дней"}]}))] * len(models)
    ctx = kit.StageContext("generation", service, config, 3)
    assert len(generation.select_top(ctx)) == 3
    assert len(ctx.measured) == 8
    assert all(result[0].get("error_rate") == 0 for result in ctx.measured.values())
    for request, _ in llm.requests:
        assert str(request.url) == base + "/chat/completions"
        assert request.headers["Authorization"] == "Bearer fixture-only"
    for payloads, max_tokens, structured in (
        (sync_requests, 700, False), ([p for _, p in llm.requests], 512, True),
    ):
        assert [p["model"] for p in payloads] == models
        for payload in payloads:
            luna = payload["model"] == "openai/gpt-6-luna"
            field = "max_completion_tokens" if luna else "max_tokens"
            assert {k for k in ("max_tokens", "max_completion_tokens") if k in payload} == {field}
            assert payload[field] == max_tokens and payload["temperature"] == 0
            assert payload.get("reasoning_effort") == ("none" if luna else None)
            assert ("response_format" in payload) == structured


def test_wrong_model_is_stage_failure(stack, monkeypatch):
    service, _, _ = stack
    service.limit = 1
    call = kit.rv.call

    def wrong_model(base, method, path, body=None, **kw):
        code, result, latency = call(base, method, path, body, **kw)
        if body:
            result["model"] = "another-model"
        return code, result, latency

    monkeypatch.setattr(kit.rv, "call", wrong_model)
    with pytest.raises(kit.StageFailure, match="другую модель"):
        generation.select_top(context(service, ["default"], ["requested-model"]))


def test_disconnected_llm_is_stage_failure(stack, monkeypatch):
    service, _, sent = stack
    monkeypatch.setattr(service, "health", lambda name: {"engine": "default", "llm_configured": False})
    with pytest.raises(kit.StageFailure, match="LLM_MODEL"):
        generation.select_top(context(service, ["default"]))
    assert not any(sent.values())
