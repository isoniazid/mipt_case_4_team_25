#!/bin/sh
# Точка входа контейнера RAG-сервиса.
# Если контейнер запущен от root (по умолчанию), выдаём папке индекса права пользователя
# приложения и запускаем приложение уже от него (не от root).
# Папка с документами монтируется только на чтение — её не трогаем.
set -e

INDEX_DIR="${INDEX_DIR:-/data/index}"
APP_UID="${APP_UID:-1654}"

if [ "$(id -u)" = "0" ]; then
    mkdir -p "$INDEX_DIR"
    chown -R "$APP_UID:$APP_UID" "$INDEX_DIR"
    exec setpriv --reuid="$APP_UID" --regid="$APP_UID" --clear-groups -- "$@"
fi

exec "$@"
