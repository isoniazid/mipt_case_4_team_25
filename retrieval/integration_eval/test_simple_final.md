# Проверка качества RAG

Коммит `9d96c45`, этапы: retrieval


# Этап `retrieval` — участник 1

движок `simple`, методы `bm25`, 88 док. / 1143 фрагм., профиль **any**


## retrieval · test_local_22.jsonl · retriever=bm25

_Baseline для `retriever=bm25|any` нет — сравнивать не с чем. Запишите: `python eval/run_eval.py --stage retrieval --update-baseline`_

| набор | метрика | baseline | сейчас | итог | что значит |
|---|---|---|---|---|---|
| evidence | text_evidence_recall@5 | — | — | — | Доля групп доказательств, полностью найденных в первых пяти чанках |
| performance | error_rate | — | 0.0% | 🆕 | запросы /search, завершившиеся ошибкой (должно быть 0) |
| performance | search_latency_p50 | — | 0.01 с | 🆕 |  |
| performance | search_latency_p95 | — | 0.01 с | 🆕 | gateway ждёт поиск 10 с |
| ranking | hit_rate@1 | — | 86.4% | 🆕 | нужный документ первым |
| ranking | hit_rate@3 | — | 100.0% | 🆕 | нужный документ в top-3 |
| ranking | hit_rate@5 | — | 100.0% | 🆕 | нужный документ в top-5 (метрика организаторов) |
| ranking | hit_rate@10 | — | 100.0% | 🆕 | нужный документ в top-10 |
| ranking | recall@5 | — | 97.7% | 🆕 | доля нужных документов в top-5 (метрика организаторов) |
| ranking | recall@10 | — | 97.7% | 🆕 | доля нужных документов в top-10 |
| ranking | mrr@10 | — | 92.4% | 🆕 | насколько высоко первый нужный документ |
| ranking | ndcg@5 | — | 92.5% | 🆕 | качество порядка в top-5 |

**Итог: ✅ не хуже baseline**
