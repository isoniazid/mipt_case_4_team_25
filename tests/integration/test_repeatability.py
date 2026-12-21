"""Повторяемость (5 баллов): 10 вопросов × 3 прогона → нет ФАКТИЧЕСКИХ противоречий между прогонами
(контракт, раздел 8, п. 4). Полного совпадения текста и набора ссылок контракт не требует: LLM может сослаться
на один документ или на два — это не противоречие. Противоречие — это:
  1) разный статус (в одном прогоне ответ, в другом отказ);
  2) нужного документа нет в sources какого-то прогона (expected_doc_ids; без разметки — у прогонов нет
     ни одного общего документа);
  3) в каком-то прогоне нет ключевого факта (answer_must_contain).
Вопросы — из eval/datasets/demo.jsonl (или из своего файла: RAG_REPEAT_DATASET=путь.jsonl, для Dataset A/B).
Кэш выключен (api.ask ставит no_cache), поэтому каждый прогон реально проходит весь конвейер.
"""
import json
import os
from pathlib import Path

import pytest

from checks import ASK_LIMIT_SEC, local_doc_ids

RUNS = 3
N_QUESTIONS = 10


@pytest.fixture(scope="module")
def repeat_questions(demo_questions):
    path = os.environ.get("RAG_REPEAT_DATASET")
    if path:
        with Path(path).open(encoding="utf-8") as f:
            items = [json.loads(line) for line in f if line.strip()]
    else:
        items = demo_questions
    return items[:N_QUESTIONS]


@pytest.mark.slow
def test_same_answers_across_runs(api, repeat_questions, request):
    if not os.environ.get("RAG_REPEAT_DATASET"):
        request.getfixturevalue("demo_corpus")  # demo-вопросы имеют смысл только на demo-корпусе
    failures = []
    for q in repeat_questions:
        mode = q.get("mode", "local_only")
        runs = []
        for _ in range(RUNS):
            r = api.ask(q["question"], mode)
            assert r.status_code == 200, f"{q['id']}: HTTP {r.status_code} {r.json}"
            assert r.elapsed_sec <= ASK_LIMIT_SEC, f"{q['id']}: {r.elapsed_sec:.1f} с"
            runs.append(r.json)
        if problems := contradictions(q, runs):
            table = " | ".join(f"{x['status']} {sorted(set(local_doc_ids(x['sources'])))}" for x in runs)
            failures.append(f"{q.get('id')} «{q['question']}»: {'; '.join(problems)} — {table}")
    assert not failures, "Фактические противоречия между прогонами:\n" + "\n".join(failures)


def normalize(text: str) -> str:
    return " ".join(text.casefold().replace("ё", "е").replace("\u00a0", " ").split())


def contradictions(q: dict, runs: list[dict]) -> list[str]:
    statuses = [x["status"] for x in runs]
    if len(set(statuses)) > 1:
        return [f"разный статус {statuses}"]
    if statuses[0] != "answered":
        return []
    problems = []
    sources = [set(local_doc_ids(x["sources"])) for x in runs]
    expected = set(q.get("expected_doc_ids") or [])
    if expected:
        if missing := [i + 1 for i, docs in enumerate(sources) if not docs & expected]:
            problems.append(f"нет {sorted(expected)} в sources прогонов {missing}")
    elif not set.intersection(*sources):
        problems.append("у прогонов нет общего документа в sources")
    for fact in q.get("answer_must_contain") or []:
        if missing := [i + 1 for i, x in enumerate(runs) if normalize(fact) not in normalize(x["answer"])]:
            problems.append(f"нет «{fact}» в ответе прогонов {missing}")
    return problems
