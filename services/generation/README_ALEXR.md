# Защищённый Generation участника AlexR

Файлы из `overlay` добавляются по соответствующим путям в корень командного репозитория. Существующие файлы остаются на месте. Сервис использует командные Pydantic-схемы и сохраняет `/health`, `/generate`, статусы и формат `citations`.

| Файлы в `services/generation` | Назначение |
| --- | --- |
| `app/alexr/asgi.py`, `app/alexr/admission.py` | Защищённая HTTP-точка входа, лимиты тела и очереди, дедлайн запроса и отмена при отключении клиента |
| `app/alexr/default_engine.py`, `app/alexr/llm.py` | Наш движок и LLM-клиент. Проверяют цитаты, ограничивают контекст, варианты моделей и расход вызовов |
| `app/alexr/prompts/` | Промпты из нашей ранее проверенной версии |
| `tests_alexr/` | Наши проверки с подменой провайдера |
| `alexr-*.env.example` | Настройки Ollama и ProxyAPI без реального ключа |
| `compose.alexr.yml` | Включает защищённую точку входа контейнера Generation и убирает публикацию его порта на хосте |

## Локальный запуск

Из `services/generation`, в Python-окружении с зависимостями команды:

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -o addopts= -q tests_alexr
Get-Content -Encoding utf8 .\alexr-ollama.env.example | ForEach-Object {
    if ($_ -match '^([^#=]+)=(.*)$') {
        [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], 'Process')
    }
}
python -m uvicorn app.alexr.asgi:app --host 127.0.0.1 --port 8002 --workers 1 --no-access-log
```

`app.alexr.asgi:app` запускает сервис; контейнер стартует `app.asgi:app`, которая указывает на то же приложение. Прежний командный вариант (`app.main:app`, реализация `default`) удалён. Gateway использует прежний `GENERATION_URL`.

## Бюджет контекста

`LLM_CONTEXT_TOKENS` задаёт полное окно модели (по умолчанию 8192). AlexR считает токены сериализованного запроса с вопросом, промптами и включённой JSON-схемой, оставляет `LLM_MAX_TOKENS` для ответа и ещё 256 токенов для оформления запроса провайдером. У самой LLM окно должно быть не меньше настроенного бюджета Generation. Для локальной Ollama текущее окно показывает поле CONTEXT в `ollama ps`. Фрагменты идут в порядке Retrieval. Сначала помещаются целые фрагменты, остаток может занять начало одного из пропущенных. Цитировать можно только видимый текст. В логах `generation.context` есть оценка размера запроса и числа включённых, исключённых и сокращённых фрагментов.

Для Qwen3 и Qwen2.5 используются официальные словари Qwen, для известных OpenAI-моделей — кодировка модели из tiktoken. При неизвестном имени (включая некоторые псевдонимы ProxyAPI) используется оценка `o200k_base` с предупреждением в логе. Если провайдер указывает другую кодировку, задайте `LLM_TOKENIZER` для основной `LLM_MODEL`: имя кодировки tiktoken или локальный путь к совместимому `tokenizer.json`. Для моделей из `LLM_ALLOWED_MODELS` кодировка выбирается по запрошенной модели. Фактическое число входных токенов можно сопоставить с `llm_usage`, если провайдер его возвращает.

Docker загружает словари Qwen, `cl100k_base` и `o200k_base` при сборке. При первом запуске без Docker соответствующие словари загружаются при инициализации движка. Для автономного запуска перенесите заполненные каталоги `HF_HOME` и `TIKTOKEN_CACHE_DIR` и установите `HF_HUB_OFFLINE=1`. При использовании собственного файла в Docker смонтируйте его только для чтения.

## Docker Compose

Из корня командного репозитория для уже настроенного Ollama задайте адрес, доступный из контейнера Generation. Например, `http://ollama:11434/v1` для Ollama в той же сети. Затем примените наш override:

```powershell
$env:LLM_BASE_URL='http://ollama:11434/v1'
docker compose -f docker-compose.yml -f services/generation/compose.alexr.yml config --quiet
docker compose -f docker-compose.yml -f services/generation/compose.alexr.yml up -d --build generation
```

Для ProxyAPI выберите `ALEXR_GENERATION_ENV_FILE=./services/generation/alexr-proxyapi.env.example` и `LLM_BASE_URL=https://api.proxyapi.ru/v1`. Передайте `LLM_API_KEY` через окружение процесса Compose после согласования бюджета. Для `qwen3:4b` в локальной Ollama ключ обычно не требуется. Compose использует один worker и оставляет порт Generation доступным в сети Compose для Gateway. [Объединение файлов Compose](https://docs.docker.com/reference/compose-file/merge/)

Лимиты действуют на один процесс. Отмена локального HTTP-вызова освобождает ресурсы Generation. Возможность остановить вычисления и списание у облачного провайдера зависит от провайдера.
