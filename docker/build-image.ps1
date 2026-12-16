# Собирает продакшн-образ RAG-сервиса с версией из файла VERSION в корне репозитория.
# Образ получает теги rag-kb:<версия> и rag-kb:latest и сохраняется в docker/rag-kb-<версия>.tar
# (для переноса на другой сервер: docker load -i rag-kb-<версия>.tar или Portainer → Images → Import).
# Для обычного локального запуска этот скрипт не нужен — хватает `docker compose up -d --build`.
# Запуск из любой папки: powershell -File docker/build-image.ps1

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$version = (Get-Content (Join-Path $root 'VERSION') -Raw).Trim()
if ($version -notmatch '^\d+\.\d+\.\d+$') { throw "В файле VERSION должна быть версия вида 1.2.3, а там: '$version'" }

$out = Join-Path $PSScriptRoot "rag-kb-$version.tar"

docker build --platform linux/amd64 --provenance=false --sbom=false `
    --build-arg APP_VERSION=$version `
    -f (Join-Path $PSScriptRoot 'Dockerfile') `
    -t "rag-kb:$version" -t 'rag-kb:latest' $root
if ($LASTEXITCODE -ne 0) { throw 'docker build завершился с ошибкой' }

docker save "rag-kb:$version" 'rag-kb:latest' -o $out
if ($LASTEXITCODE -ne 0) { throw 'docker save завершился с ошибкой' }

Write-Host "Готово: rag-kb:$version -> $out"
