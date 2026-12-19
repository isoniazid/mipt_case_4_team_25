"""Пайплайн отбора лучшей комбинации RAG (запуск: python eval/run_pipeline.py, настройки: eval/ci.toml).

  retrieval.py   участник 1 — select_top() → топ методов поиска, summary()
  generation.py  участник 2 — select_top() → топ «реализация × модель», summary()
  combos.py      участник 4 — evaluate() каждой комбинации топов, pick_winner(), summary()
  kit.py         каркас (не править): типы кандидатов, контекст этапа ctx, прогон метрик
"""
