import { fileURLToPath, URL } from 'node:url';

import { defineConfig } from 'vite';
import plugin from '@vitejs/plugin-react';
import fs from 'fs';
import { env } from 'process';

// Версия релиза — из файла VERSION в корне решения (общий для сервера, клиента и Docker-образа)
const versionFile = fileURLToPath(new URL('../../VERSION', import.meta.url));
const appVersion = fs.existsSync(versionFile) ? fs.readFileSync(versionFile, 'utf8').trim() : 'dev';

// В режиме разработки (npm run dev) запросы к API проксируются на запущенный сервер .NET.
// Порт сервера — переменная PORT (как у самого сервера), по умолчанию 8000.
const target = env.API_URL ?? `http://localhost:${env.PORT ?? '8000'}`;

// https://vitejs.dev/config/
export default defineConfig(({ command }) => ({
    plugins: [plugin()],
    define: {
        __APP_VERSION__: JSON.stringify(appVersion),
    },
    resolve: {
        alias: {
            '@': fileURLToPath(new URL('./src', import.meta.url)),
        },
    },
    server: command === 'serve'
        ? {
            port: parseInt(env.DEV_SERVER_PORT || '5173'),
            proxy: {
                // Эндпоинты контракта и дополнительные: /health, /index, /ask, /search, /api/*, Swagger
                '^/(health|index|ask|search)$': { target },
                '^/(api|docs|openapi)/': { target },
            },
        }
        : undefined,
}));
