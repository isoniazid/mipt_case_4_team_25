# Проверка качества RAG

Коммит `117ab93`, этапы: retrieval


# Этап `retrieval` — участник 1

движок `team`, методы `bm25, semantic`, 3 док. / 3 фрагм., профиль **any**


## retrieval · demo.jsonl · retriever=bm25

_Baseline для `retriever=bm25|any` нет — сравнивать не с чем. Запишите: `python eval/run_eval.py --stage retrieval --update-baseline`_

| набор | метрика | baseline | сейчас | итог | что значит |
|---|---|---|---|---|---|
| evidence | text_evidence_recall@5 | — | — | — | Доля групп доказательств, полностью найденных в первых пяти чанках |
| performance | error_rate | — | 0.0% | 🆕 | запросы /search, завершившиеся ошибкой (должно быть 0) |
| performance | search_latency_p50 | — | 0.00 с | 🆕 |  |
| performance | search_latency_p95 | — | 0.01 с | 🆕 | gateway ждёт поиск 10 с |
| performance | index_time | — | 0.49 с | 🆕 | POST /index (контракт: ≤ 5 мин) |
| performance | documents_indexed | — | 3 | 🆕 | сколько документов проиндексировано |
| performance | index_issues | — | 0 | 🆕 | проблемные файлы при индексации |
| ranking | hit_rate@1 | — | 100.0% | 🆕 | нужный документ первым |
| ranking | hit_rate@3 | — | 100.0% | 🆕 | нужный документ в top-3 |
| ranking | hit_rate@5 | — | 100.0% | 🆕 | нужный документ в top-5 (метрика организаторов) |
| ranking | hit_rate@10 | — | 100.0% | 🆕 | нужный документ в top-10 |
| ranking | recall@5 | — | 100.0% | 🆕 | доля нужных документов в top-5 (метрика организаторов) |
| ranking | recall@10 | — | 100.0% | 🆕 | доля нужных документов в top-10 |
| ranking | mrr@10 | — | 100.0% | 🆕 | насколько высоко первый нужный документ |
| ranking | ndcg@5 | — | 100.0% | 🆕 | качество порядка в top-5 |

## retrieval · demo.jsonl · retriever=semantic

_Baseline для `retriever=semantic|any` нет — сравнивать не с чем. Запишите: `python eval/run_eval.py --stage retrieval --update-baseline`_

| набор | метрика | baseline | сейчас | итог | что значит |
|---|---|---|---|---|---|
| evidence | text_evidence_recall@5 | — | — | — | Доля групп доказательств, полностью найденных в первых пяти чанках |
| performance | error_rate | — | 0.0% | 🆕 | запросы /search, завершившиеся ошибкой (должно быть 0) |
| performance | search_latency_p50 | — | 0.03 с | 🆕 |  |
| performance | search_latency_p95 | — | 0.04 с | 🆕 | gateway ждёт поиск 10 с |
| performance | index_time | — | 0.49 с | 🆕 | POST /index (контракт: ≤ 5 мин) |
| performance | documents_indexed | — | 3 | 🆕 | сколько документов проиндексировано |
| performance | index_issues | — | 0 | 🆕 | проблемные файлы при индексации |
| ranking | hit_rate@1 | — | 100.0% | 🆕 | нужный документ первым |
| ranking | hit_rate@3 | — | 100.0% | 🆕 | нужный документ в top-3 |
| ranking | hit_rate@5 | — | 100.0% | 🆕 | нужный документ в top-5 (метрика организаторов) |
| ranking | hit_rate@10 | — | 100.0% | 🆕 | нужный документ в top-10 |
| ranking | recall@5 | — | 100.0% | 🆕 | доля нужных документов в top-5 (метрика организаторов) |
| ranking | recall@10 | — | 100.0% | 🆕 | доля нужных документов в top-10 |
| ranking | mrr@10 | — | 100.0% | 🆕 | насколько высоко первый нужный документ |
| ranking | ndcg@5 | — | 100.0% | 🆕 | качество порядка в top-5 |

**Итог: ✅ не хуже baseline**
