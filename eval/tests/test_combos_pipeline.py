"""Тесты этапа 3 пайплайна (eval/pipeline/combos.py): балл, допуск, победитель, саммари. Стек и LLM не нужны.

  python -m pytest eval/tests/test_combos_pipeline.py
"""
import json
import sys
from pathlib import Path

import pytest

EVAL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(EVAL))

import run_pipeline  # noqa: E402
from evalkit import Record  # noqa: E402
from pipeline import combos, kit  # noqa: E402
from pipeline.kit import Combo, GenerationCandidate, Measurement, RetrievalCandidate, StageFailure  # noqa: E402

ANSWER = {"id": "Q1", "question": "Какой лимит?", "expected_status": "answered", "expected_doc_ids": ["A"],
          "answer_must_contain": ["150000"]}
REFUSE = {"id": "Q2", "question": "Чего нет в базе?", "expected_status": "insufficient_evidence", "expected_doc_ids": []}


def record(item, status="answered", answer="", sources=("A",), retrieved=("A", "B"), http=200):
    return Record(item=item, combo="x", http_status=http, latency_sec=1.0, response={
        "status": status, "answer": answer,
        "sources": [{"doc_id": d, "source_type": "local", "excerpt": "", "url": None} for d in sources],
        "retrieved": [{"doc_id": d, "source_type": "local", "rank": i, "score": 1.0, "excerpt": ""}
                      for i, d in enumerate(retrieved, 1)],
        "external_source": {"used": False, "status": "disabled"}})


class Ctx:
    """Минимальный контекст этапа: measure() отдаёт заранее заданные замеры."""

    def __init__(self, by_method=None, config=None):
        self.by_method, self.config = by_method or {}, config or {}
        self.datasets, self.warnings = [Path("demo.jsonl")], []

    def measure(self, combo):
        return self.by_method[combo.retrieval.method]

    def warn(self, message):
        self.warnings.append(message)


def combo(method="bm25", engine="default", model="m"):
    return Combo(RetrievalCandidate(method), GenerationCandidate(model, engine))


def measurement(records, regressions=(), mrr=1.0, p95=1.0, variant="llm=m", baseline=None):
    return Measurement("demo.jsonl", variant, {"mrr@5": mrr, "latency_p95": p95, "status_accuracy": 1.0}, {},
                       {"x": 1.0} if baseline is None else baseline, list(regressions), [], records)


def evaluate_all(ctx):
    return [combos.evaluate(combo(m), ctx) for m in ctx.by_method]


# ---------------------------------------------------------------- балл за один вопрос

@pytest.mark.parametrize("answer", ["Лимит 150000 руб. [1]", "Лимит 150 000 руб.", "Лимит 150\u00a0000 руб."])
def test_full_answer_gets_two_points(answer):
    g = combos.grade(record(ANSWER, answer=answer))
    assert (g.answers, g.sources, g.retrieval, g.reason) == (2, 1, 1, "")


def test_partial_answer_gets_one_point():
    item = {**ANSWER, "answer_must_contain": ["2500", "5"]}
    g = combos.grade(record(item, answer="Суточные 2500 рублей"))
    assert g.answers == 1
    assert g.reason == "нет фактов: 5"


@pytest.mark.parametrize("answer", ["Через 30 дней", "Есть в документе [3]", "Пункт 13"])
def test_number_is_not_found_inside_other_number_or_citation(answer):
    assert combos.grade(record({**ANSWER, "answer_must_contain": ["3"]}, answer=answer)).answers == 0


@pytest.mark.parametrize("fact, answer, points", [
    ("2", "В течение двух рабочих дней", 2), ("3 рабочих дней", "В течение трёх рабочих дней", 2),
    ("1", "Это один из документов", 0)])
def test_number_written_as_word(fact, answer, points):
    assert combos.grade(record({**ANSWER, "answer_must_contain": [fact]}, answer=answer)).answers == points


def test_reference_number_written_as_word():
    item = {**ANSWER, "answer_must_contain": [], "reference_answer": "Через семь дней."}
    assert combos.grade(record(item, answer="Не позднее 7 дней")).answers == 2
    assert combos.grade(record(item, answer="Не позднее 17 дней")).answers == 0


def test_text_fact_is_case_insensitive():
    item = {**ANSWER, "answer_must_contain": ["запрещено"]}
    assert combos.grade(record(item, answer="Использование Запрещено.")).answers == 2


@pytest.mark.parametrize("answer, points", [
    ("Авансовый отчёт сдают в бухгалтерию после командировки", 2),
    ("Отчёт сдают в бухгалтерию", 1),
    ("Отпуск согласует руководитель", 0)])
def test_without_facts_answer_is_compared_with_reference(answer, points):
    item = {**ANSWER, "answer_must_contain": [],
            "reference_answer": "Авансовый отчёт сдаётся в бухгалтерию после командировки"}
    g = combos.grade(record(item, answer=answer))
    assert g.answers == points and g.checked


def test_question_without_facts_and_reference_is_flagged():
    g = combos.grade(record({**ANSWER, "answer_must_contain": []}, answer="что-то"))
    assert g.answers == 2 and not g.checked


def test_refusal_rules():
    assert combos.grade(record(REFUSE, "insufficient_evidence", sources=())).answers == 2
    wrong = combos.grade(record(REFUSE, "answered", "выдумка"))
    assert (wrong.answers, wrong.sources, wrong.retrieval) == (0, None, None)
    false_refusal = combos.grade(record(ANSWER, "insufficient_evidence", sources=()))
    assert (false_refusal.answers, false_refusal.sources, false_refusal.retrieval) == (0, 0, 1)
    assert false_refusal.reason == "отказ вместо ответа"


def test_technical_error_is_never_a_correct_refusal():
    assert combos.grade(record(REFUSE, "error")).answers == 0
    assert combos.grade(record(ANSWER, "answered", "150000", http=500)).answers == 0
    assert combos.grade(Record(item=ANSWER, combo="x", error="timeout")).reason == "технический сбой"


def test_several_documents_are_scored_partially():
    item = {**ANSWER, "expected_doc_ids": ["A", "C"]}
    g = combos.grade(record(item, answer="150000", sources=("A",), retrieved=("A", "B")))
    assert g.sources == 0.5
    assert g.retrieval == 0.75          # HitRate 1, Recall 0.5


# ---------------------------------------------------------------- итог и веса

def test_score_uses_organizer_weights():
    g = [combos.grade(record(ANSWER, answer="не знаю", sources=("A",)))]     # ответы 0, источники 1, поиск 1
    assert combos.score(g, combos.WEIGHTS)["score"] == pytest.approx(100 * 35 / 70)


def test_weights_from_config():
    ctx = Ctx({"bm25": [measurement([record(ANSWER, answer="не знаю")])]}, {"weights": {"answers": 0}})
    assert combos.evaluate(combo(), ctx).metrics["score"] == pytest.approx(100)


@pytest.mark.parametrize("weights", [{"speed": 1}, {"answers": -1}, {"answers": "35"}, [1],
                                     {"answers": 0, "sources": 0, "retrieval": 0}])
def test_bad_weights_fail_the_stage(weights):
    with pytest.raises(StageFailure):
        combos.evaluate(combo(), Ctx({"bm25": []}, {"weights": weights}))


# ---------------------------------------------------------------- допуск и победитель

def test_best_score_wins():
    ctx = Ctx({"bad": [measurement([record(ANSWER, answer="нет")])], "good": [measurement([record(ANSWER, answer="150000")])]})
    assert combos.pick_winner(evaluate_all(ctx), ctx).combo.retrieval.method == "good"


def test_regression_excludes_even_the_best():
    ctx = Ctx({"best": [measurement([record(ANSWER, answer="150000")], ["error_rate > 0"])],
               "worse": [measurement([record(ANSWER, answer="нет")])]})
    results = evaluate_all(ctx)
    winner = combos.pick_winner(results, ctx)
    assert winner.combo.retrieval.method == "worse"
    text = combos.summary(results, winner, ctx)
    assert "### Не допущены" in text and "error_rate > 0" in text


def test_tie_is_broken_by_mrr_then_stage_order_not_speed():
    r = [record(ANSWER, answer="150000")]
    ctx = Ctx({"a": [measurement(r, mrr=0.5, p95=0.1)], "b": [measurement(r, p95=3)], "c": [measurement(r, p95=2)]})
    results = evaluate_all(ctx)
    winner = combos.pick_winner(results, ctx)
    assert winner.combo.retrieval.method == "b"
    assert "баллы равны" in combos.summary(results, winner, ctx)


# ---------------------------------------------------------------- цена

PRICES = {"dear": {"input": 4, "output": 16}, "cheap": {"input": 0.4, "output": 1.6}}


def two_models(cheap_wrong, total=10, **config):
    """Дорогая модель отвечает на всё, дешёвая ошибается в cheap_wrong вопросах из total."""
    items = [{**ANSWER, "id": f"Q{i}"} for i in range(total)]
    ctx = Ctx(config={"prices": PRICES, **config})
    answers = {"dear": ["150000"] * total, "cheap": ["нет"] * cheap_wrong + ["150000"] * (total - cheap_wrong)}
    ctx.measure = lambda c: [measurement([record(i, answer=a) for i, a in zip(items, answers[c.generation.model])])]
    results = [combos.evaluate(combo(model=m), ctx) for m in ("dear", "cheap")]
    winner = combos.pick_winner(results, ctx)
    return winner.combo.generation.model, combos.summary(results, winner, ctx), ctx


def test_cheaper_model_wins_when_quality_is_close():
    model, text, _ = two_models(cheap_wrong=1)
    assert model == "cheap"
    assert "дешевле" in text and "в 10.0 раза" in text and "решила цена" in text
    assert "| 🏆 1 | `bm25 + default · cheap`" in text


def test_price_does_not_beat_proven_quality():
    model, text, _ = two_models(cheap_wrong=3)
    assert model == "dear"
    assert "решила цена" not in text


def test_summary_does_not_credit_price_when_winner_leads_anyway():
    items = [{**ANSWER, "id": f"Q{i}"} for i in range(10)]
    ctx = Ctx(config={"prices": PRICES})
    ctx.measure = lambda c: [measurement([record(i, answer="нет" if c.generation.model == "dear" and i["id"] == "Q0" else "150000")
                                          for i in items])]
    results = [combos.evaluate(combo(model=m), ctx) for m in ("dear", "cheap")]
    text = combos.summary(results, combos.pick_winner(results, ctx), ctx)
    assert "дешевле" in text and "решила цена" not in text and "преимущество не доказано" in text


def test_zero_margin_uses_price_only_on_equal_score():
    assert two_models(cheap_wrong=1, price_margin=0)[0] == "dear"
    assert two_models(cheap_wrong=0, price_margin=0)[0] == "cheap"


def test_unknown_price_falls_back_to_quality_with_warning():
    model, _, ctx = two_models(cheap_wrong=1, prices={"dear": PRICES["dear"]})
    assert model == "dear"
    assert "цена не учтена" in ctx.warnings[0]


@pytest.mark.parametrize("config", [{"prices": {"m": {"input": 1}}}, {"prices": {"m": 5}}, {"prices": [1]}, {"price_margin": -1}])
def test_bad_price_config_fails_the_stage(config):
    ctx = Ctx({"bm25": [measurement([record(ANSWER, answer="150000")])]}, config)
    with pytest.raises(StageFailure):
        combos.pick_winner(evaluate_all(ctx), ctx)


def test_default_model_price_is_taken_from_measurement():
    ctx = Ctx({"bm25": [measurement([record(ANSWER)], variant="retriever=bm25,llm=cheap")]}, {"prices": PRICES})
    assert combos.evaluate(combo(model=None), ctx).metrics["price"] == pytest.approx((10 * 0.4 + 1.6) / 11)


def test_no_winner_when_nothing_passed():
    ctx = Ctx({"a": [measurement([record(ANSWER)], ["x"])], "empty": []})
    results = evaluate_all(ctx)
    assert combos.pick_winner(results, ctx) is None
    assert "Победителя нет" in combos.summary(results, None, ctx)


def test_warns_when_llm_is_off():
    ctx = Ctx({"bm25": [measurement([record(ANSWER)], variant="llm=extractive")]})
    combos.evaluate(combo(), ctx)
    assert "LLM не подключена" in ctx.warnings[0]


# ---------------------------------------------------------------- саммари

def test_summary_explains_the_choice():
    items = [{**ANSWER, "id": f"Q{i}"} for i in range(4)]
    last = record(items[3], answer="|нет|", sources=("A",))
    ctx = Ctx({"a": [measurement([record(i, answer="150000") for i in items], baseline={})],
               "b": [measurement([record(i, answer="150000") for i in items[:3]] + [last])]})
    results = evaluate_all(ctx)
    text = combos.summary(results, combos.pick_winner(results, ctx), ctx)
    assert "🏆 1" in text and "нет baseline" in text
    assert "Ответы лучше в вопросах: Q3; хуже: нет" in text
    assert "преимущество не доказано" in text
    assert "ответы 35, источники 20, поиск 15" in text


def test_summary_survives_crashed_evaluate():
    """Каркас подставляет пустой ComboResult, если evaluate() упала: саммари всё равно должно выйти."""
    ctx = Ctx({"a": [measurement([record(ANSWER, answer="150000")])]})
    results = evaluate_all(ctx) + [kit.ComboResult(combo("b"), passed=False, problems=["evaluate() не отработала"])]
    assert "evaluate() не отработала" in combos.summary(results, combos.pick_winner(results, ctx), ctx)


# ---------------------------------------------------------------- весь каркас с подменёнными сервисами

def test_full_pipeline_picks_winner_and_writes_report(monkeypatch, tmp_path):
    """run_pipeline.py --stage combos: два метода поиска, один теряет факт → отчёт и победитель."""
    questions = {}
    for name in ("demo", "demo_hard"):
        for line in (EVAL / "datasets" / f"{name}.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line)
                questions[item["question"]] = item

    def call(base, method, path, body=None, timeout=0):
        if path == "/health":
            generation = {"status": "ok", "engine": "default", "model": "test-model"}
            search = {"status": "ok", "engine": "test", "methods": ["bm25", "semantic"], "default_method": "bm25"}
            return 200, {**search, **generation, "index_ready": True, "llm_configured": True,
                         "components": {"retrieval": search, "generation": generation}}, 0.0
        if path == "/index":
            return 200, {"status": "ok", "documents_indexed": 7, "chunks_indexed": 18}, 0.0
        item = questions[body["question"]]
        broken = body["retriever"] == "semantic" and item["id"] == "HARD-07"
        answer = "" if broken else " ; ".join(item.get("answer_must_contain") or [])
        docs = item["expected_doc_ids"]
        return 200, record(item, item["expected_status"], answer, docs, docs or ["DEMO-HR-001"]).response, 0.5

    monkeypatch.setattr(kit.rv, "call", call)
    monkeypatch.setenv("DOCS_PATH", "./data/demo")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    config = tmp_path / "ci.toml"
    config.write_text('documents = "data/demo"\n[retrieval]\nmethods = ["all"]\ndatasets = ["eval/datasets/demo.jsonl"]\n'
                      '[generation]\nengines = ["default"]\ndatasets = ["eval/datasets/demo_generation.jsonl"]\n'
                      '[combos]\ndatasets = ["eval/datasets/demo.jsonl", "eval/datasets/demo_hard.jsonl"]\n', encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["run_pipeline.py", "--stage", "combos", "--config", str(config),
                                      "--out-dir", str(tmp_path)])

    assert run_pipeline.main() == 0
    result = json.loads((tmp_path / "pipeline.json").read_text(encoding="utf-8"))
    assert result["winner"]["retrieval"]["method"] == "bm25"
    assert len(result["combos"]) == 2
    report = (tmp_path / "pipeline-report.md").read_text(encoding="utf-8")
    assert "🏆 Победитель" in report and "### Почему эта комбинация" in report and "HARD-07" in report
