
"""Модульные тесты гибридного поиска."""

import pytest

from app.engine import Hit
from app.hybrid_retriever import (
    parent_id,
    aggregate_semantic,
    normalize_scores,
    fuse_scores,
    hybrid_search
)


CONFIG = {
    "source_top_k": 200,
    "rrf": {"depth": 3, "k": 10},
    "weighted_fusion": {"depth": 3, "alpha": 0.6}
}


def hit(cid, score, text="Текст"):
    return Hit(
        chunk_id=cid,
        doc_id="doc",
        text=text,
        score=score
    )


def test_parent_id():
    """Восстановление идентификатора исходного чанка."""
    assert parent_id("doc_0001_s01") == "doc_0001"
    assert parent_id("doc_0001_s02") == "doc_0001"
    assert parent_id("doc_0001") == "doc_0001"


def test_semantic_aggregation():
    """Выбор максимальной оценки среди подфрагментов."""
    hits = [
        hit("doc_0001_s01", 0.9),
        hit("doc_0002", 0.8),
        hit("doc_0001_s02", 0.7)
    ]

    assert aggregate_semantic(hits) == [
        ("doc_0001", 0.9),
        ("doc_0002", 0.8)
    ]


def test_normalization():
    """Нормализация оценок в диапазон от 0 до 1."""
    assert normalize_scores([
        ("a", 10),
        ("b", 5),
        ("c", 0)
    ]) == {
        "a": 1.0,
        "b": 0.5,
        "c": 0.0
    }


def test_equal_scores():
    """Обработка одинаковых исходных оценок."""
    assert normalize_scores([
        ("a", 5),
        ("b", 5)
    ]) == {"a": 1.0, "b": 1.0}


def test_rrf():
    """Проверка формулы RRF."""
    bm25 = [hit("a", 10), hit("b", 5)]
    semantic = [hit("b", 0.9), hit("c", 0.8)]

    result = fuse_scores(
        bm25, semantic, "rrf", CONFIG
    )

    assert [cid for cid, _ in result] == [
        "b", "a", "c"
    ]

    assert dict(result) == pytest.approx({
        "a": 1 / 11,
        "b": 1 / 12 + 1 / 11,
        "c": 1 / 12
    })


def test_weighted_fusion():
    """Проверка взвешенного объединения оценок."""
    bm25 = [
        hit("a", 10),
        hit("b", 5),
        hit("c", 0)
    ]

    semantic = [
        hit("b", 1.0),
        hit("d", 0.5),
        hit("c", 0.0)
    ]

    result = fuse_scores(
        bm25, semantic, "weighted_fusion", CONFIG
    )

    assert [cid for cid, _ in result] == [
        "b", "a", "d", "c"
    ]

    assert dict(result) == pytest.approx({
        "a": 0.6,
        "b": 0.7,
        "c": 0.0,
        "d": 0.2
    })


@pytest.mark.parametrize(
    "method", ["rrf", "weighted_fusion"]
)
def test_empty_rankings(method):
    """Корректная обработка пустого корпуса."""
    assert fuse_scores(
        [], [], method, CONFIG
    ) == []


@pytest.mark.parametrize(
    "method", ["rrf", "weighted_fusion"]
)
def test_tie_break(method):
    """Детерминированная сортировка равных оценок."""
    result = fuse_scores(
        [hit("b", 1)],
        [hit("a", 1)],
        method,
        {
            **CONFIG,
            "weighted_fusion": {
                "depth": 3,
                "alpha": 0.5
            }
        }
    )

    assert [cid for cid, _ in result] == ["a", "b"]


@pytest.mark.parametrize(
    "method", ["rrf", "weighted_fusion"]
)
def test_depth_limit(method):
    """Исключение кандидатов за пределами глубины."""
    bm25 = [
        hit("a", 4),
        hit("b", 3),
        hit("c", 2),
        hit("d", 1)
    ]

    result = fuse_scores(
        bm25, [], method, CONFIG
    )

    assert "d" not in dict(result)
    assert len(result) == 3


@pytest.mark.parametrize(
    "method", ["rrf", "weighted_fusion"]
)
def test_full_parent_text(method):
    """Возвращение полного текста вместо подфрагмента."""
    calls = []

    def search_base(question, top_k, base_method):
        calls.append((question, top_k, base_method))

        if base_method == "bm25":
            return [hit("doc_0002", 10)]

        return [
            hit("doc_0001_s01", 0.9, "Часть текста"),
            hit("doc_0001_s02", 0.8, "Продолжение")
        ]

    def load_parents(ids):
        return {
            cid: hit(cid, 0, "Полный исходный текст")
            for cid in ids
        }

    result = hybrid_search(
        "Вопрос", 2, method, CONFIG,
        search_base, load_parents
    )

    assert calls == [
        ("Вопрос", 200, "bm25"),
        ("Вопрос", 200, "semantic")
    ]

    assert len(result) == 2

    assert {r.chunk_id for r in result} == {
        "doc_0001", "doc_0002"
    }

    assert all(
        r.text == "Полный исходный текст"
        for r in result
    )


def test_missing_parent():
    """Отсутствие исходного чанка вызывает явную ошибку."""
    def search_base(question, top_k, method):
        return [hit("doc_0001", 1)]

    with pytest.raises(RuntimeError):
        hybrid_search(
            "Вопрос", 1, "rrf", CONFIG,
            search_base, lambda ids: {}
        )


def test_unknown_method():
    """Неизвестный метод поиска отклоняется."""
    with pytest.raises(ValueError):
        fuse_scores([], [], "unknown", CONFIG)
