"""Интеграционные тесты гибридного поиска через Gateway."""

import pytest

from checks import ASK_LIMIT_SEC, ask_problems, local_doc_ids


METHODS = ["bm25", "semantic", "rrf", "weighted_fusion"]
HYBRID_METHODS = ["rrf", "weighted_fusion"]

QUESTION = (
    "Сколько календарных дней длится ежегодный "
    "основной оплачиваемый отпуск?"
)

EXPECTED_DOC = "DEMO-HR-001"


def test_hybrid_methods_available(health, demo_corpus):
    """Проверяем доступность всех четырёх методов."""
    methods = health["components"]["retrieval"]["methods"]
    assert set(METHODS) <= set(methods), methods


@pytest.mark.parametrize("method", HYBRID_METHODS)
def test_hybrid_ask(api, demo_corpus, method):
    """Проверяем прохождение гибридного метода через Gateway."""
    response = api.ask(
        QUESTION,
        mode="local_only",
        retriever=method,
        top_k=5
    )

    assert response.status_code == 200, response.json

    body = response.json

    # Проверяем соблюдение общего контракта.
    problems = ask_problems(body, "local_only")
    assert not problems, problems

    # Исключаем техническую ошибку и подмену метода.
    assert body["status"] != "error", body
    assert body["retriever"] == method, body

    # Проверяем результаты поиска.
    ids = local_doc_ids(body["retrieved"])

    assert EXPECTED_DOC in ids, ids
    assert len(ids) == len(set(ids)), ids
    assert set(ids) <= demo_corpus, ids
    assert len(ids) == min(5, len(demo_corpus)), ids

    # Проверяем соблюдение ограничения по времени.
    assert response.elapsed_sec <= ASK_LIMIT_SEC
