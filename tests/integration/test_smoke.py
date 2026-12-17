"""Пример теста: стек жив и отвечает. Остальное пишет участник 4 — идеи в README.md рядом.

Шаблон нового файла:

    def test_что_проверяем(api):
        r = api.ask("Сколько дней длится ежегодный отпуск?")
        assert r.status_code == 200
        assert r.json["status"] == "answered"
"""


def test_health_is_up(api, health):
    r = api.get("/health")
    assert r.status_code == 200
    assert r.json["status"] == "ok"
    assert health["index_ready"] is True
