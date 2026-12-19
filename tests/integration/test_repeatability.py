"""Повторяемость (5 баллов): 10 вопросов × 3 прогона → одинаковый status и одинаковые doc_id в sources.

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
            runs.append((r.json["status"], sorted(set(local_doc_ids(r.json["sources"])))))
        if len(set(map(str, runs))) > 1:
            failures.append(f"{q.get('id')} «{q['question']}»: " + " | ".join(f"{s} {d}" for s, d in runs))
    assert not failures, "Разные результаты между прогонами:\n" + "\n".join(failures)
