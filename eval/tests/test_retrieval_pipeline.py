"""Автоматические тесты алгоритма отбора методов Retrieval."""

import sys
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]

# Подключаем реализованный этап пайплайна.
sys.path.insert(0, str(REPO_DIR / "eval"))

from pipeline.retrieval import select_top, summary, RANKING
from pipeline.kit import RetrievalCandidate, Measurement


# Создаём тестовый контекст с заранее заданными метриками.
class TestContext:

    def __init__(self, data, top_n=3):
        self.data = data
        self.top_n = top_n
        self.state = {}
        self.failures = []
        self.warnings = []
        self.datasets = [Path("synthetic.jsonl")]
        self.index_info = None

    def pool(self):
        return [RetrievalCandidate(name) for name in self.data]

    def measure(self, candidate):
        return self.data[candidate.method]

    def warn(self, message):
        self.warnings.append(message)

    def fail(self, message):
        self.failures.append(message)


# Формируем искусственные результаты измерений.
def measurement(
    evidence=0.8,
    recall=0.9,
    hit=0.95,
    ndcg=0.85,
    mrr=0.85,
    latency=0.1,
    regressions=None
):
    return [Measurement(
        dataset="synthetic.jsonl",
        variant="synthetic",
        metrics=dict(zip(
            RANKING,
            [evidence, recall, hit, ndcg, mrr, latency]
        )),
        meta={},
        baseline={"recall@5": 0.9},
        regressions=regressions or [],
        failures=[]
    )]


# Вспомогательная функция проверки порядка кандидатов.
def check(name, data, expected, top_n=3, failed=False):
    ctx = TestContext(data, top_n)
    selected = select_top(ctx)
    actual = [c.method for c in selected]

    assert actual == expected, (name, actual, expected)
    assert bool(ctx.failures) == failed, name
    assert isinstance(summary(ctx), str)

    print(f"PASS: {name}")




def test_retrieval_selection():
    # 1. Приоритет полноты извлечения доказательств.
    check(
        "Приоритет Text Evidence Recall@5",
        {
            "bm25": measurement(evidence=0.9, recall=0.85),
            "semantic": measurement(evidence=0.8, recall=0.95)
        },
        ["bm25", "semantic"]
    )

    # 2. При равной доказательной метрике сравниваем Recall@5.
    check(
        "Приоритет Recall@5",
        {
            "bm25": measurement(recall=0.85),
            "semantic": measurement(recall=0.95)
        },
        ["semantic", "bm25"]
    )

    # 3. При равном качестве выбираем более быстрый метод.
    check(
        "Приоритет скорости при равном качестве",
        {
            "bm25": measurement(latency=0.01),
            "semantic": measurement(latency=0.1)
        },
        ["bm25", "semantic"]
    )

    # 4. Исключаем кандидата с нарушением обязательного порога.
    check(
        "Исключение кандидата с ошибками",
        {
            "bm25": measurement(),
            "semantic": measurement(
                evidence=0.99,
                regressions=["error_rate > 0"]
            )
        },
        ["bm25"]
    )

    # 5. Проверяем отсутствие доказательной разметки.
    check(
        "Отсутствие доказательной разметки",
        {
            "bm25": measurement(evidence=None, recall=0.85),
            "semantic": measurement(evidence=None, recall=0.95)
        },
        ["semantic", "bm25"]
    )

    # 6. Проверяем ограничение количества кандидатов.
    check(
        "Ограничение top_n",
        {
            "bm25": measurement(evidence=0.8),
            "semantic": measurement(evidence=0.7),
            "hybrid": measurement(evidence=0.9)
        },
        ["hybrid", "bm25"],
        top_n=2
    )

    # 7. Все кандидаты нарушают обязательные требования.
    check(
        "Отсутствие допустимых кандидатов",
        {
            "bm25": measurement(regressions=["error_rate > 0"]),
            "semantic": measurement(regressions=["index_time > 290"])
        },
        [],
        failed=True
    )

    # 8. Проверяем отсутствие кандидатов в пуле.
    check(
        "Пустой пул кандидатов",
        {},
        [],
        failed=True
    )

    # 9. Проверяем воспроизводимость при равенстве всех метрик.
    check(
        "Полное равенство метрик",
        {
            "semantic": measurement(),
            "bm25": measurement()
        },
        ["bm25", "semantic"]
    )

    # 10. Проверяем отсутствие обязательной метрики.
    check(
        "Отсутствие Recall@5",
        {
            "bm25": measurement(recall=None),
            "semantic": measurement()
        },
        ["semantic"]
    )

    print("\nВсе 10 тестов пройдены. PASS")