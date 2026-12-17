# syntax=docker/dockerfile:1
#
# Образ gateway: React-фронтенд и ASP.NET API в одном контейнере (порт 8000).
# Поиск и генерация — отдельные образы services/retrieval и services/generation.
# Обычно собирается через docker compose (docker-compose.yml в корне репозитория)
# или скриптом docker/build-image.ps1. Вручную, из корня репозитория:
#   docker build -f docker/Dockerfile --build-arg APP_VERSION=0.1.0 -t rag-kb:0.1.0 .
#
# Структура папок внутри стадий повторяет репозиторий, чтобы клиент и сервер
# нашли файл VERSION в корне решения.

# ---------- 1. Сборка клиента (Vite) ----------
FROM node:22-bookworm-slim AS client
WORKDIR /src/RagWebsite/ragwebsite.client
COPY RagWebsite/ragwebsite.client/package.json RagWebsite/ragwebsite.client/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY VERSION /src/VERSION
COPY RagWebsite/ragwebsite.client/ ./
RUN npm run build

# ---------- 2. Сборка сервера; клиент кладётся в wwwroot ----------
FROM mcr.microsoft.com/dotnet/sdk:10.0 AS server
WORKDIR /src/RagWebsite/RagWebsite.Server
COPY RagWebsite/RagWebsite.Server/RagWebsite.Server.csproj ./
RUN dotnet restore RagWebsite.Server.csproj
COPY VERSION /src/VERSION
COPY RagWebsite/RagWebsite.Server/ ./
COPY --from=client /src/RagWebsite/ragwebsite.client/dist/ wwwroot/
RUN dotnet publish RagWebsite.Server.csproj \
    -c Release -o /app/publish --no-restore /p:UseAppHost=false

# ---------- 3. Итоговый образ ----------
FROM mcr.microsoft.com/dotnet/aspnet:10.0 AS final
ARG APP_VERSION=dev
LABEL org.opencontainers.image.title="RAG knowledge base" \
      org.opencontainers.image.version="${APP_VERSION}"
WORKDIR /app
COPY --from=server /app/publish ./

# ASPNETCORE_HTTP_PORTS очищаем: порт задаёт переменная PORT (контракт проверки).
ENV PORT=8000 \
    ASPNETCORE_HTTP_PORTS= \
    HOME=/home/app

# Запуск не от root: пользователь app есть в базовом образе
USER $APP_UID

EXPOSE 8000

# Готовность: /health отвечает 200 (bash есть в базовом образе, curl — нет)
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 \
    CMD bash -c 'exec 3<>/dev/tcp/127.0.0.1/${PORT:-8000} && printf "GET /health HTTP/1.0\r\nHost: localhost\r\n\r\n" >&3 && head -1 <&3 | grep -q " 200 "'

ENTRYPOINT ["dotnet", "RagWebsite.Server.dll"]
