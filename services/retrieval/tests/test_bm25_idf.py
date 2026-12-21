"""Регрессионные тесты положительного IDF для BM25."""

import pytest
import yaml
from docx import Document

from app.bm25_retriever import BM25Retriever


@pytest.mark.parametrize("n", [1, 2, 3])
def test_bm25_small_corpus(tmp_path, n):
    """Проверяем индексацию и ранжирование на малых корпусах."""

    config = {
        "retrieval": {
            "method": "bm25",
            "chunking": {
                "chunk_size_words": 200,
                "overlap_ratio": 0.0
            },
            "tokenizer": "T3",
            "bm25": {
                "k1": 1.5,
                "b": 1.0,
                "epsilon": 0.1
            },
            "top_k": 5
        }
    }

    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(config), encoding="utf-8"
    )

    data_dir = tmp_path / "documents"
    data_dir.mkdir()

    texts = [
        "Пароль 12 символов",
        "Пароль смена учетная запись пользователь",
        "Настройка сетевого оборудования"
    ]

    for i, text in enumerate(texts[:n], 1):
        doc = Document()
        doc.add_paragraph(text)
        doc.save(data_dir / f"doc_{i}.docx")

    retriever = BM25Retriever(config_path)
    report = retriever.reindex(data_dir)

    assert report["documents_indexed"] == n
    assert report["chunks_indexed"] == n
    assert not report["issues"]

    assert all(v > 0 for v in retriever.index.idf.values())

    results = retriever.search("Пароль 12 символов")

    assert len(results) == n
    assert results[0]["doc_id"] == "doc_1"
    assert results[0]["score"] > 0
    assert all(r["score"] >= 0 for r in results)

    if n == 3:
        assert results[-1]["doc_id"] == "doc_3"
        assert results[-1]["score"] == 0

    # Запрос без совпадений должен давать нулевые оценки
    results = retriever.search("космонавтика")
    assert all(r["score"] == 0 for r in results)
