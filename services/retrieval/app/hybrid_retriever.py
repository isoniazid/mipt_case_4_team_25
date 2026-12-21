
"""Объединение результатов BM25 и семантического поиска."""

import math
import re
from pathlib import Path

import yaml

from .engine import Hit


HYBRID_METHODS = ("rrf", "weighted_fusion")


def load_hybrid_config(path):
    """Загружает и проверяет параметры гибридного поиска."""
    cfg = yaml.safe_load(
        Path(path).read_text(encoding="utf-8")
    )["retrieval"]["hybrid"]

    limit = cfg["source_top_k"]

    if type(limit) is not int or limit <= 0:
        raise ValueError("Некорректный source_top_k")

    for method in HYBRID_METHODS:
        depth = cfg[method]["depth"]

        if type(depth) is not int or not 1 <= depth <= limit:
            raise ValueError("Некорректная глубина поиска")

    k = cfg["rrf"]["k"]

    if not math.isfinite(k) or k <= 0:
        raise ValueError("Некорректный параметр k")

    alpha = cfg["weighted_fusion"]["alpha"]

    if not math.isfinite(alpha) or not 0 <= alpha <= 1:
        raise ValueError("Некорректный вес BM25")

    return cfg


def parent_id(chunk_id):
    """Восстанавливает идентификатор исходного фрагмента."""
    return re.sub(r"_s\d+$", "", chunk_id)


def aggregate_semantic(hits):
    """Объединяет подфрагменты по максимальной оценке E5."""
    scores = {}

    for hit in hits:
        cid = parent_id(hit.chunk_id)

        scores[cid] = max(
            scores.get(cid, -math.inf),
            hit.score
        )

    # При равных оценках сохраняем исходный порядок.
    return sorted(
        scores.items(),
        key=lambda item: -item[1]
    )


def normalize_scores(ranking):
    """Выполняет нормализацию Min-Max."""
    if not ranking:
        return {}

    values = [score for _, score in ranking]

    minimum = min(values)
    maximum = max(values)

    if maximum == minimum:
        return {cid: 1.0 for cid, _ in ranking}

    return {
        cid: (score - minimum) / (maximum - minimum)
        for cid, score in ranking
    }


def fuse_scores(bm25_hits, semantic_hits, method, config):
    """Рассчитывает итоговые оценки исходных фрагментов."""

    if method not in HYBRID_METHODS:
        raise ValueError(f"Неизвестный метод: {method}")

    depth = config[method]["depth"]

    bm25 = [
        (hit.chunk_id, hit.score)
        for hit in bm25_hits[:depth]
    ]

    semantic = aggregate_semantic(semantic_hits)[:depth]

    scores = {}

    if method == "rrf":
        k = config[method]["k"]

        for ranking in (bm25, semantic):
            for rank, (cid, _) in enumerate(ranking, start=1):
                scores[cid] = (
                    scores.get(cid, 0.0)
                    + 1.0 / (k + rank)
                )

    else:
        alpha = config[method]["alpha"]

        bm25_norm = normalize_scores(bm25)
        semantic_norm = normalize_scores(semantic)

        for cid in bm25_norm.keys() | semantic_norm.keys():
            scores[cid] = (
                alpha * bm25_norm.get(cid, 0.0)
                + (1.0 - alpha) * semantic_norm.get(cid, 0.0)
            )

    # При равных итоговых оценках сортируем по chunk_id.
    return sorted(
        scores.items(),
        key=lambda item: (-item[1], item[0])
    )


def hybrid_search(question, top_k, method, config,
                  search_base, load_parents):
    """Выполняет гибридный поиск через существующие индексы."""

    limit = config["source_top_k"]

    bm25_hits = search_base(question, limit, "bm25")
    semantic_hits = search_base(question, limit, "semantic")

    ranking = fuse_scores(
        bm25_hits,
        semantic_hits,
        method,
        config
    )[:top_k]

    if not ranking:
        return []

    # Получаем полные тексты только итоговых фрагментов.
    parents = load_parents([cid for cid, _ in ranking])

    result = []

    for cid, score in ranking:

        if cid not in parents:
            raise RuntimeError(
                f"Не найден исходный фрагмент: {cid}"
            )

        parent = parents[cid]

        result.append(Hit(
            chunk_id=cid,
            doc_id=parent.doc_id,
            text=parent.text,
            score=score,
            title=parent.title,
            section=parent.section
        ))

    return result
