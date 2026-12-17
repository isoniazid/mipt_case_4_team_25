"""Тесты встроенного simple-движка (заглушки). Когда перейдёте на свой движок — пишите рядом свои."""
import pytest

from app.engine import create_engine
from app.simple_engine import SimpleBm25Engine, tokenize

from conftest import make_docx

pytestmark = pytest.mark.skipif(create_engine().name != "simple", reason="тесты только для simple-движка")


def test_tokenize_stems_russian():
    assert tokenize("отпуска") == tokenize("отпуск")
    assert "и" not in tokenize("отпуск и командировка")


def test_bad_files_go_to_issues(tmp_path):
    make_docx(tmp_path / "OK-1.docx", "Документ", ["Нормальный текст документа."])
    (tmp_path / "BROKEN-2.docx").write_bytes(b"not a zip")
    (tmp_path / "old.pdf").write_bytes(b"%PDF")
    make_docx(tmp_path / "EMPTY-3.docx", "", [])
    stats = SimpleBm25Engine().reindex(tmp_path)
    assert stats.documents_indexed == 1
    by_file = {i.file: i for i in stats.issues}
    assert by_file["BROKEN-2.docx"].severity == "error"
    assert by_file["old.pdf"].severity == "warning"
    assert "EMPTY-3.docx" in by_file
