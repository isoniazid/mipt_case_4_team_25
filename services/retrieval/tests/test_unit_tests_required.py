"""Сторож: CI красный, пока у движка поиска нет своих юнит-тестов (участник 1).

Контрактные тесты (test_contract.py) проверяют только HTTP-обвязку сервиса. Логику поиска — BM25,
семантику, нарезку на фрагменты, обработку битых файлов — должны проверять юнит-тесты автора движка.

Куда писать: services/retrieval/tests_team/test_*.py (своя папка, CI запускает её отдельным прогоном)
или services/retrieval/tests/test_*.py. Этот файл не удаляйте — он сам перестанет падать, когда
появится хотя бы MIN_TESTS тестов.
"""
import re
from pathlib import Path

SERVICE = Path(__file__).resolve().parent.parent
FRAMEWORK = {"test_contract.py", "test_unit_tests_required.py"}   # тесты каркаса — не в счёт
MIN_TESTS = 5
TEST_DEF = re.compile(r"^\s*(?:async\s+)?def\s+test_\w+", re.MULTILINE)


def count_unit_tests() -> dict[str, int]:
    files = [*SERVICE.glob("tests/**/test_*.py"), *SERVICE.glob("tests_*/**/test_*.py")]
    found = {}
    for f in files:
        if f.name in FRAMEWORK and f.parent.name == "tests":
            continue
        n = len(TEST_DEF.findall(f.read_text(encoding="utf-8", errors="replace")))
        if n:
            found[f.relative_to(SERVICE).as_posix()] = n
    return found


def test_engine_has_unit_tests():
    found = count_unit_tests()
    total = sum(found.values())
    assert total >= MIN_TESTS, (
        f"У движка поиска {total} юнит-тестов из минимум {MIN_TESTS} (найдено: {found or 'ничего'}). "
        "Участник 1: напишите тесты своего кода в services/retrieval/tests_team/test_*.py — что покрыть, "
        "см. services/retrieval/README.md, раздел «Юнит-тесты движка (обязательно)»."
    )
