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
retrieval pytest ─┼──► integration: docker compose up → контрактные тесты → eval против baseline
generation pytest ┘                → сценарий «Википедия упала»
```

| Проверка | Что делает | Кто чинит, если упала |
|---|---|---|
| **Gateway (.NET + React)** | `dotnet build`, `npm run lint`, `npm run build` | участник 3 |
| **Сервис retrieval (pytest)** | `pytest` в `services/retrieval` | участник 1 |
| **Сервис generation (pytest)** | `pytest` в `services/generation` | участник 2 |
| **Интеграция + метрики качества** | весь стек в Docker на `data/demo`: `tests/integration` (интеграционные тесты), `eval/run_eval.py` (метрики по этапам — retrieval, generation, e2e — против `eval/baselines/`), тесты с маркером `external_failure` при недоступной Википедии | участник 4 + автор изменения |

Отчёт eval лежит в двух местах: **Summary** запуска (Actions → запуск → Summary) и артефакт `eval-report`
(там же `eval-results.json` со всеми ответами — для разбора ошибок).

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

Всё необязательно: без настроек CI работает без LLM (профиль `nollm`).

| Где | Имя | Зачем |
|---|---|---|
| Secrets | `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | гонять eval с настоящей LLM (профиль `llm`). Расход на demo-датасете — копейки за запуск. |
| Variables | `RETRIEVAL_ENGINE` | `team` — проверять в CI движок участника 1 (по умолчанию `simple`) |
| Variables | `RETRIEVAL_WITH_TORCH` | `1` — собирать retrieval-образ с torch (для семантического поиска) |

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

# 3. Контракт и метрики
pip install pytest
pytest tests/integration -v
python eval/run_eval.py
```
