import json
import re
import sys
from functools import partial
from pathlib import Path

import httpx
import pytest

from app.alexr import asgi as alexr
from app.alexr.default_engine import DefaultEngine as AlexrEngine

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "eval"))
import run_pipeline as runner
from pipeline import generation, kit


NO = json.dumps({"status": "insufficient_evidence", "answer": "", "citations": []})
QUOTE = "28 календарных дней"
YES = json.dumps({"status": "answered", "answer": QUOTE, "citations": [{"source_id": 1, "quote": QUOTE}]})


@pytest.fixture
def stack(monkeypatch, client, fake_llm):
    """Настоящий /generate реализации alexr; только LLM, Compose и часы заменены."""
    monkeypatch.setattr(kit.Stack, "use_engine", lambda self, engine: setattr(self, "engine", engine))
    stack = kit.Stack({"generation": "generation"}, kit.ROOT / "data/demo", [], None, False)
    stack.engine = "alexr"
    requests = []

    def call(base, method, path, body=None, timeout=None):
        if method == "GET":
            return 200, client.get(path).json(), 0.01
        requests.append(body)
        response = client.post(path, json=body)
        return response.status_code, response.json(), 0.25
    monkeypatch.setattr(kit.rv, "call", call)
    yield stack, fake_llm, requests


def allow_models(monkeypatch, models):
    """alexr пускает только разрешённые модели — политика читается при создании движка."""
    monkeypatch.setenv("LLM_ALLOWED_MODELS", ",".join(models))
    monkeypatch.setattr(alexr.state, "engine", AlexrEngine())


def reply_by_model(monkeypatch, content_for):
    """LLM отвечает в зависимости от запрошенной модели: content_for(model) → JSON-ответ.
    YES (цитата про 28 дней) уходит только туда, где эта цитата есть в контексте, иначе — отказ:
    alexr проверяет цитаты, и выдуманная цитата была бы ошибкой, а не ответом."""
    async def handler(request):
        payload = json.loads(request.content)
        content = content_for(payload["model"])
        if content == YES:
            text = json.dumps(payload["messages"], ensure_ascii=False)
            found = re.search(r'\\"source_id\\": (\d+)[^}]*?' + QUOTE, text)
            content = NO if not found else json.dumps({"status": "answered", "answer": QUOTE, "citations": [
                {"source_id": int(found.group(1)), "quote": QUOTE}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
    monkeypatch.setattr("app.alexr.llm.httpx.AsyncClient",
                        partial(httpx.AsyncClient, transport=httpx.MockTransport(handler)))


def context(stack, models=()):
    return kit.StageContext("generation", stack, {"datasets": [str(generation.DEMO)],
                            "engines": ["alexr"], "models": list(models)}, 3)


def test_demo_ranking_and_handoff(stack, monkeypatch, tmp_path):
    service, llm, sent = stack
    cases = kit.rv.load_dataset(generation.DEMO, None)
    llm.replies = [(200, YES)] + [(200, NO)] * (len(cases) - 1)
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
    assert len(sent) == len(cases) == len(llm.requests)
    assert all(body["fragments"] == case["fragments"] for body, case in zip(sent, cases))
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    top = runner.previous_top(tmp_path, "generation", [])
    assert [c.engine for c in top] == ["alexr"]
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
    allow_models(monkeypatch, ["timeout", "working"])
    reply_by_model(monkeypatch, lambda model: YES)
    ctx = context(service, ["timeout", "working"])
    top = generation.select_top(ctx)
    assert [c.model for c in top] == ["working"]
    assert ctx.measured["alexr · timeout"][0].get("error_rate") == 1
    assert "100.0%" in generation.summary(ctx)
    with pytest.raises(kit.StageFailure, match="Нет проверенных"):
        generation.select_top(context(service, ["timeout"]))


def test_dataset_a_rejected_before_llm(stack):
    service, _, sent = stack
    ctx = context(service)
    ctx.datasets = [kit.EVAL / "datasets/dev_A.jsonl"]
    with pytest.raises(kit.StageFailure, match="demo_generation"):
        generation.select_top(ctx)
    assert not sent


def test_local_dataset_a_never_sent_in_actions(stack, monkeypatch, tmp_path):
    service, llm, sent = stack
    ctx = context(service)
    ctx.config["local_dataset_a"] = True
    dataset = tmp_path / "dev_A_generation.jsonl"
    dataset.write_text(generation.DEMO.read_text(encoding="utf-8").splitlines()[0], encoding="utf-8")
    ctx.datasets = [dataset]
    monkeypatch.setattr(generation, "IN_ACTIONS", True)
    with pytest.raises(kit.StageFailure, match="demo_generation"):
        generation.select_top(ctx)
    assert not sent
    monkeypatch.setattr(generation, "IN_ACTIONS", False)
    llm.replies = [(200, YES)]
    assert len(generation.select_top(ctx)) == 1
    assert dataset.name in generation.summary(ctx)

def test_tied_pool_capped_at_three(stack, monkeypatch):
    service, _, _ = stack
    service.limit = 1
    allow_models(monkeypatch, ["one", "two", "three", "four"])
    reply_by_model(monkeypatch, lambda model: NO)
    ctx = context(service, ["one", "two", "three", "four"])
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

    monkeypatch.setattr(kit.rv, "call", different_latency)
    allow_models(monkeypatch, ["slow", "fast", "correct"])
    reply_by_model(monkeypatch, lambda model: YES if model == "correct" else NO)
    ctx = context(service, ["slow", "fast", "correct"])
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
    allow_models(monkeypatch, models)
    llm.replies = [(200, YES)] * len(models)
    ctx = kit.StageContext("generation", service, config, 3)
    assert config["engines"] == ["alexr"]
    assert len(generation.select_top(ctx)) == 3
    assert len(ctx.measured) == len(models)
    assert all(result[0].get("error_rate") == 0 for result in ctx.measured.values())
    for request, _ in llm.requests:
        assert str(request.url) == base + "/chat/completions"
        assert request.headers["Authorization"] == "Bearer fixture-only"
    payloads = [p for _, p in llm.requests]
    assert [p["model"] for p in payloads] == models
    for payload in payloads:
        luna = payload["model"] == "openai/gpt-6-luna"
        field = "max_completion_tokens" if luna else "max_tokens"
        assert {k for k in ("max_tokens", "max_completion_tokens") if k in payload} == {field}
        assert payload[field] == 512 and payload["temperature"] == 0
        assert payload.get("reasoning_effort") == ("none" if luna else None)
        assert "response_format" in payload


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
    allow_models(monkeypatch, ["requested-model"])
    reply_by_model(monkeypatch, lambda model: YES)
    with pytest.raises(kit.StageFailure, match="другую модель"):
        generation.select_top(context(service, ["requested-model"]))


def test_disconnected_llm_is_stage_failure(stack, monkeypatch):
    service, _, sent = stack
    monkeypatch.setattr(service, "health", lambda name: {"engine": "alexr", "llm_configured": False})
    with pytest.raises(kit.StageFailure, match="LLM_MODEL"):
        generation.select_top(context(service))
    assert not sent
