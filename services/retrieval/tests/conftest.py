"""Общие фикстуры. Тесты не трогают папки репозитория: индекс и документы — во временных папках."""
import os
import tempfile
from pathlib import Path

import pytest

_tmp = Path(tempfile.mkdtemp(prefix="retrieval-tests-"))
os.environ["DATA_DIR"] = str(_tmp / "empty-data")
os.environ["INDEX_DIR"] = str(_tmp / "index")
os.environ["AUTO_INDEX_ON_START"] = "false"
# Контрактные тесты гоняют движок участника 1 только на BM25: модель E5 не скачивается, тесты быстрые.
# Семантику проверяйте своими юнит-тестами (tests_team/), их можно пометить @pytest.mark.slow.
os.environ.setdefault("SEMANTIC_ENABLED", "false")

from docx import Document  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def make_docx(path: Path, title: str, paragraphs: list[str], table: list[list[str]] | None = None) -> Path:
    doc = Document()
    doc.add_heading(title, level=1)
    for p in paragraphs:
        doc.add_paragraph(p)
    if table:
        t = doc.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, value in enumerate(row):
                t.cell(r, c).text = value
    doc.save(str(path))
    return path


@pytest.fixture(scope="session")
def docs_dir(tmp_path_factory) -> Path:
    """Маленький корпус: отпуска, пароли, командировки (с таблицей)."""
    d = tmp_path_factory.mktemp("docs")
    make_docx(d / "HR-001.docx", "Регламент отпусков",
              ["Ежегодный оплачиваемый отпуск составляет 28 календарных дней.",
               "Заявление на отпуск подаётся за 14 дней до начала."])
    make_docx(d / "IT-002.docx", "Информационная безопасность",
              ["Пароль должен содержать не менее 12 символов.",
               "Пароль меняется каждые 90 дней."])
    make_docx(d / "FIN-003.docx", "Командировки",
              ["Нормы суточных приведены в таблице."],
              [["Направление", "Суточные"], ["Москва", "1000"], ["Зарубеж", "2500"]])
    return d


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def indexed(client, docs_dir):
    r = client.post("/index", json={"data_dir": str(docs_dir)})
    assert r.status_code == 200, r.text
    return r.json()
