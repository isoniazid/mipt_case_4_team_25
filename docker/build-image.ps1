# Собирает образы всех сервисов (gateway, retrieval, generation) с версией из файла VERSION
# и сохраняет их в docker/rag-<версия>.tar — для переноса на другой сервер
# (docker load -i rag-<версия>.tar или Portainer → Images → Import).
# Для обычного локального запуска этот скрипт не нужен — хватает `docker compose up -d --build`.
# Запуск из любой папки: powershell -File docker/build-image.ps1

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$version = (Get-Content (Join-Path $root 'VERSION') -Raw).Trim()
if ($version -notmatch '^\d+\.\d+\.\d+$') { throw "В файле VERSION должна быть версия вида 1.2.3, а там: '$version'" }

$images = @(
    @{ Name = 'rag-gateway';    File = (Join-Path $PSScriptRoot 'Dockerfile');                           Context = $root },
    @{ Name = 'rag-retrieval';  File = (Join-Path $root 'services/retrieval/Dockerfile');  Context = (Join-Path $root 'services/retrieval') },
    @{ Name = 'rag-generation'; File = (Join-Path $root 'services/generation/Dockerfile'); Context = (Join-Path $root 'services/generation') }
)

$tags = @()
foreach ($img in $images) {
    docker build --platform linux/amd64 --provenance=false --sbom=false `
        --build-arg APP_VERSION=$version `
        -f $img.File -t "$($img.Name):$version" -t "$($img.Name):latest" $img.Context
    if ($LASTEXITCODE -ne 0) { throw "docker build $($img.Name) завершился с ошибкой" }
    $tags += "$($img.Name):$version", "$($img.Name):latest"
}

$out = Join-Path $PSScriptRoot "rag-$version.tar"
docker save @tags -o $out
if ($LASTEXITCODE -ne 0) { throw 'docker save завершился с ошибкой' }

Write-Host "Готово: $($tags -join ', ') -> $out"
