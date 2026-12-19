# CI: что происходит после мержа в `main`

## Как работать (для всех участников)

1. Работаете в **своей ветке** (`Zmeypython`, `AlexR_Branch`, …), коммитите и пушите сколько угодно:
   на push в свою ветку CI не запускается.
2. Когда готово, откройте на GitHub **Pull Request в `main`**, покажите команде и смержите.
3. **После мержа** CI запускается сам: собирает всё, гоняет тесты и метрики против baseline.
4. Результат — на вкладке **Actions** (и значок ✅/❌ у коммита в `main`). Красное → откройте запуск,
   нажмите на упавшую проверку и смотрите лог. Ниже есть таблица «что упало → что делать».
5. Если после вашего мержа CI красный — чините следующим PR (или откатите свой: `git revert`).

Чтобы не ловить проблемы уже в `main`, перед мержем прогоните то же самое локально (раздел внизу)
или запустите CI вручную на своей ветке: **Actions → CI → Run workflow → выбрать ветку**.

## Что проверяет CI (`.github/workflows/ci.yml`)

```
gateway ──────────┐
retrieval pytest ─┼──► integration: docker compose up → интеграционные тесты
generation pytest ┘                → eval ВСЕХ вариантов против их baseline → сводная таблица вариантов
                                   → сценарий «Википедия упала»
```

### Какие варианты сравниваются

CI не проверяет «одну сборку»: на каждом этапе прогоняются все варианты, которые есть у команды,
и каждый сравнивается со своим baseline, а в конце — между собой.

| Этап | Варианты | Как переключаются |
|---|---|---|
| retrieval (участник 1) | каждый метод движка `team`: `bm25` (baseline из ТЗ), `semantic` (E5 ONNX INT8) | в запросе (`method`) — один стек |
| generation (участник 2) | реализация `default` (код команды) и `alexr` (защищённый сервис AlexR) × каждая модель LLM | реализация — перезапуском контейнера generation (`GENERATION_ENGINE`), модель — в запросе |
| e2e (участник 4) | реализация generation × метод поиска × модель — полная матрица связок | так же |

Пример на demo с одной моделью: retrieval — 2 варианта, generation — 2, e2e — 2 × 2 = 4 на каждый датасет.
Вторая модель (переменная `EVAL_LLM_MODELS`) удваивает generation и e2e.

Метка варианта (и ключ baseline) собирается из `/health` сервисов, например
`retrieval=team,generation=alexr,retriever=semantic,llm=openai/gpt-4.1-mini`, поэтому вариант никогда
не сравнивается с чужим baseline. Новый вариант без baseline помечается `🆕` и не валит CI.

**Основная связка и эксперименты.** Первая реализация в `EVAL_GENERATION_ENGINES` (по умолчанию `default`) —
основная: её ухудшения и нарушения контракта валят CI. Остальные (`alexr`) гоняются как эксперимент
(`run_eval.py --report-only`): их провалы видны в сводной таблице с пометкой «эксперимент», но CI не красят.
Когда команда решит, что основной должна стать другая реализация, поменяйте порядок: `alexr default`.

| Проверка | Что делает | Кто чинит, если упала |
|---|---|---|
| **Gateway (.NET + React)** | `dotnet build`, `npm run lint`, `npm run build` | участник 3 |
| **Сервис retrieval (pytest)** | `pytest` в `services/retrieval` (+ папки `tests_*`, если есть) | участник 1 |
| **Сервис generation (pytest)** | `pytest` в `services/generation` и `tests_alexr` | участник 2 |
| **Интеграция + метрики всех вариантов** | весь стек в Docker на `data/demo` с движком поиска `team`: `tests/integration`, `eval/run_eval.py` по всем вариантам (см. выше) против `eval/baselines/`, `eval/compare.py` — сводная таблица, тесты с маркером `external_failure` при недоступной Википедии | участник 4 + автор изменения |

Отчёт лежит в двух местах:
- **Summary** запуска (Actions → запуск → Summary): сводная таблица вариантов по каждому этапу и датасету
  (лучшее значение в столбце — жирным, последний столбец — «не хуже своего baseline»), ниже под спойлерами —
  подробные отчёты по каждому прогону;
- артефакт `eval-report`: `eval-comparison.md` и `eval-results-*.json` со всеми ответами — для разбора ошибок.
  Сводку можно пересобрать локально: `python eval/compare.py eval-results-*.json`.

Запускается после мержа (push) в `main` и вручную. Новый запуск не отменяет предыдущий — каждый мерж
проверяется отдельно.

### Что упало → что делать

| Симптом | Что делать |
|---|---|
| Упал `pytest` сервиса | Запустите `pytest` локально в папке сервиса — увидите тот же тест. |
| `test_contract.py` в сервисе | Сломан контракт (`contracts/*.md`). Верните поля как были или договоритесь об изменении. |
| `tests/integration` | Стек ведёт себя не так, как ждёт тест участника 4. Текст ошибки — в логе шага; как запустить локально — [tests/integration/README.md](../tests/integration/README.md). |
| eval: `❌ хуже` | Метрика упала больше допустимого. По разделу отчёта видно, чей этап: `retrieval` — участник 1, `generation` — участник 2, `e2e` — участник 4. Раскрывашка «Что не так» — конкретные вопросы. Если ухудшение осознанное — `--update-baseline` (см. `eval/README.md`). |
| eval: `index_time ❌ > 290` | Индексация не укладывается в лимит контракта (5 минут). Участник 1. |
| eval: `error_rate ❌` | Ответы со `status: "error"`: сервис команды не ответил или упал. Причина — в отчёте и в шаге «Логи контейнеров». |
| eval: «не готов за 300 с» | Сервис не поднялся или индексация слишком долгая. Логи — в шаге «Логи контейнеров». |
| `contract_violations ❌` | Ответ `/ask` нарушает контракт. Какие вопросы и что именно — в отчёте. |

## Настройки CI (Settings → Secrets and variables → Actions)

Без настроек CI работает без LLM (профиль `nollm`): generation отвечает первым фрагментом, и сравнение
реализаций generation почти ничего не показывает. Для настоящего эксперимента нужны секреты LLM.

| Где | Имя | Зачем |
|---|---|---|
| Secrets | `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | eval с настоящей LLM (профиль `llm`). Например ProxyAPI: `https://api.proxyapi.ru/v1`, свой ключ, `openai/gpt-4.1-mini`. Baseline в репозитории записаны на `openai/gpt-4.1-mini` — другая модель покажется как `🆕`. |
| Variables | `EVAL_LLM_MODELS` | модели для матрицы через запятую, например `openai/gpt-4.1-mini,openai/gpt-4o-mini`. Пусто — только `LLM_MODEL`. Модели с рассуждениями (`o3`, `gpt-5`) не берите — они не принимают `temperature: 0`. |
| Variables | `EVAL_GENERATION_ENGINES` | реализации generation через пробел, по умолчанию `default alexr` |
| Variables | `EVAL_RETRIEVERS` | методы поиска через запятую, по умолчанию `all` — все, что отдаёт retrieval-сервис |
| Variables | `RETRIEVAL_ENGINE` | движок поиска, по умолчанию `team` (код участника 1); `simple` — заглушка |
| Variables | `RETRIEVAL_WITH_TORCH` | по умолчанию `1` — готовить модель E5 при сборке образа (без неё останется только BM25) |

Расход на demo с одной моделью — около 150 запросов к LLM за запуск (generation 2 × 17, e2e 4 × 29),
для `gpt-4.1-mini` это копейки. Под CI лучше завести отдельный ключ с лимитом трат.

## CD (`.github/workflows/cd.yml`) — пока выключен

Автоматического деплоя нет: workflow запускается только вручную (Actions → CD → Run workflow). Он собирает
три образа (`rag-gateway`, `rag-retrieval`, `rag-generation`) и публикует их в GitHub Packages. Чтобы включить
публикацию после каждого мержа, раскомментируйте блок `push` в начале `cd.yml`.

## Проверить локально то же, что CI

Из корня репозитория:

```powershell
# 1. Тесты сервисов
cd services/retrieval;  pip install -r requirements-dev.txt; pytest; cd ../..
cd services/generation; pip install -r requirements-dev.txt; pytest; cd ../..

# 2. Весь стек на demo-документах
$env:DOCS_PATH="./data/demo"; docker compose up -d --build

# 3. Контракт и метрики (движок поиска team: $env:RETRIEVAL_ENGINE="team"; $env:RETRIEVAL_WITH_TORCH="1" перед шагом 2)
pip install pytest
pytest tests/integration -v
python eval/run_eval.py --stage retrieval --reindex --retriever all --out-json eval-results-retrieval.json
python eval/run_eval.py --stage generation,e2e --retriever all --out-json eval-results-gen-default.json

# 4. Вторая реализация generation и сводная таблица
$env:GENERATION_ENGINE="alexr"; docker compose up -d --no-deps generation
python eval/run_eval.py --stage generation,e2e --retriever all --out-json eval-results-gen-alexr.json
python eval/compare.py eval-results-*.json
```
