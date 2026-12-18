# Защищённый Generation участника AlexR

Комплект рассчитан на командный `ryzhkov` @ `40c137052e41217d0be5a9fb45844db6d4166752`. Файлы из `overlay` добавляются по соответствующим путям в корень командного репозитория. Существующие файлы остаются на месте. Сервис использует командные Pydantic-схемы и сохраняет `/health`, `/generate`, статусы и формат `citations`.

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

`app.alexr.asgi:app` запускает защищённый сервис. Обычная точка входа `app.main:app` запускает исходный командный вариант. Gateway в обоих случаях использует прежний `GENERATION_URL`.

## Docker Compose

Из корня командного репозитория для уже настроенного Ollama задайте адрес, доступный из контейнера Generation. Например, `http://ollama:11434/v1` для Ollama в той же сети. Затем примените наш override:

```powershell
$env:LLM_BASE_URL='http://ollama:11434/v1'
docker compose -f docker-compose.yml -f services/generation/compose.alexr.yml config --quiet
docker compose -f docker-compose.yml -f services/generation/compose.alexr.yml up -d --build generation
```

Для ProxyAPI выберите `ALEXR_GENERATION_ENV_FILE=./services/generation/alexr-proxyapi.env.example` и `LLM_BASE_URL=https://api.proxyapi.ru/v1`. Передайте `LLM_API_KEY` через окружение процесса Compose после согласования бюджета. Для `qwen3:4b` в локальной Ollama ключ обычно не требуется. Compose использует один worker и оставляет порт Generation доступным в сети Compose для Gateway. [Объединение файлов Compose](https://docs.docker.com/reference/compose-file/merge/)

Лимиты действуют на один процесс. Отмена локального HTTP-вызова освобождает ресурсы Generation. Возможность остановить вычисления и списание у облачного провайдера зависит от провайдера.
