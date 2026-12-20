"""Проверки обработки документов и смены корпуса."""

from docx import Document
from app.bm25_retriever import BM25Retriever
from app.team_engine import CONFIGS


def make_document(folder, name, text):
    folder.mkdir(parents=True, exist_ok=True)
    doc = Document()
    doc.add_paragraph(text)
    doc.save(folder / f"{name}.docx")


def make_retriever():
    return BM25Retriever(CONFIGS / "bm25_config.yaml")


def test_corrupted_document(tmp_path):
    make_document(tmp_path, "valid", "Ежегодный отпуск")
    (tmp_path / "broken.docx").write_bytes(b"invalid docx")

    r = make_retriever()
    report = r.reindex(tmp_path)

    assert report["documents_indexed"] == 1
    assert report["issues"]
    assert r.search("отпуск")[0]["doc_id"] == "valid"


def test_empty_document(tmp_path):
    make_document(tmp_path, "valid", "Ежегодный отпуск")
    make_document(tmp_path, "empty", "")

    r = make_retriever()
    report = r.reindex(tmp_path)

    assert report["documents_indexed"] == 1
    assert report["issues"]
    assert r.search("отпуск")[0]["doc_id"] == "valid"


def test_duplicate_document_id(tmp_path):
    make_document(tmp_path / "a", "same", "Ежегодный отпуск")
    make_document(tmp_path / "b", "same", "Настройка сети")
    make_document(tmp_path, "unique", "Защита информации")

    r = make_retriever()
    report = r.reindex(tmp_path)

    assert report["documents_indexed"] == 2
    assert report["issues"]
    assert r.search("защита информации")[0]["doc_id"] == "unique"


def test_corpus_switch(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"

    make_document(first, "old", "Ежегодный отпуск")
    make_document(second, "new", "Настройка сети")

    r = make_retriever()

    r.reindex(first)
    assert r.search("отпуск")[0]["doc_id"] == "old"

    r.reindex(second)
    hits = r.search("настройка сети")

    assert hits
    assert all(h["doc_id"] == "new" for h in hits)
