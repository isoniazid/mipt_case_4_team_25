# Проверка качества RAG

Коммит `9d96c45`, этапы: retrieval


# Этап `retrieval` — участник 1

движок `team`, методы `bm25, semantic`, 88 док. / 1064 фрагм., профиль **any**


## retrieval · test_local_22.jsonl · retriever=bm25

_Baseline для `retriever=bm25|any` нет — сравнивать не с чем. Запишите: `python eval/run_eval.py --stage retrieval --update-baseline`_

| набор | метрика | baseline | сейчас | итог | что значит |
|---|---|---|---|---|---|
| evidence | text_evidence_recall@5 | — | — | — | Доля групп доказательств, полностью найденных в первых пяти чанках |
| performance | error_rate | — | 0.0% | 🆕 | запросы /search, завершившиеся ошибкой (должно быть 0) |
| performance | search_latency_p50 | — | 0.02 с | 🆕 |  |
| performance | search_latency_p95 | — | 0.02 с | 🆕 | gateway ждёт поиск 10 с |
| ranking | hit_rate@1 | — | 77.3% | 🆕 | нужный документ первым |
| ranking | hit_rate@3 | — | 90.9% | 🆕 | нужный документ в top-3 |
| ranking | hit_rate@5 | — | 95.5% | 🆕 | нужный документ в top-5 (метрика организаторов) |
| ranking | hit_rate@10 | — | 100.0% | 🆕 | нужный документ в top-10 |
| ranking | recall@5 | — | 93.2% | 🆕 | доля нужных документов в top-5 (метрика организаторов) |
| ranking | recall@10 | — | 100.0% | 🆕 | доля нужных документов в top-10 |
| ranking | mrr@10 | — | 85.7% | 🆕 | насколько высоко первый нужный документ |
| ranking | ndcg@5 | — | 86.6% | 🆕 | качество порядка в top-5 |

<details><summary>Что не так (первые случаи)</summary>

- **ranking**: QA-08: Какими документами подтверждается уничтожение персональных данных при неавтомати — ждали ['A-PDN-016'], top-5: ['A-PDN-006', 'A-PDN-009', 'A-PDN-014', 'A-PDN-017', 'A-PDN-015']

</details>

## retrieval · test_local_22.jsonl · retriever=semantic

_Baseline для `retriever=semantic|any` нет — сравнивать не с чем. Запишите: `python eval/run_eval.py --stage retrieval --update-baseline`_

| набор | метрика | baseline | сейчас | итог | что значит |
|---|---|---|---|---|---|
| evidence | text_evidence_recall@5 | — | — | — | Доля групп доказательств, полностью найденных в первых пяти чанках |
| performance | error_rate | — | 0.0% | 🆕 | запросы /search, завершившиеся ошибкой (должно быть 0) |
| performance | search_latency_p50 | — | 0.05 с | 🆕 |  |
| performance | search_latency_p95 | — | 0.07 с | 🆕 | gateway ждёт поиск 10 с |
| ranking | hit_rate@1 | — | 86.4% | 🆕 | нужный документ первым |
| ranking | hit_rate@3 | — | 100.0% | 🆕 | нужный документ в top-3 |
| ranking | hit_rate@5 | — | 100.0% | 🆕 | нужный документ в top-5 (метрика организаторов) |
| ranking | hit_rate@10 | — | 100.0% | 🆕 | нужный документ в top-10 |
| ranking | recall@5 | — | 97.7% | 🆕 | доля нужных документов в top-5 (метрика организаторов) |
| ranking | recall@10 | — | 100.0% | 🆕 | доля нужных документов в top-10 |
| ranking | mrr@10 | — | 93.2% | 🆕 | насколько высоко первый нужный документ |
| ranking | ndcg@5 | — | 93.2% | 🆕 | качество порядка в top-5 |

**Итог: ✅ не хуже baseline**
