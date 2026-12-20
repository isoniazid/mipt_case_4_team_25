"""Клиент OpenAI-совместимого Chat Completions API (POST {LLM_BASE_URL}/chat/completions).
Подходит для OpenAI, ProxyAPI, OpenRouter, Ollama, vLLM — меняются только переменные окружения."""
from __future__ import annotations

import os
import re
import time

import httpx


class LlmError(Exception):
    pass


def completion_options(base_url: str, model: str | None, max_tokens: int,
                       token_limit_field: str = "max_tokens", reasoning_effort: str = "") -> dict:
    if model in {"openai/gpt-6-luna", "gpt-6-luna"} and httpx.URL(base_url).host == "api.proxyapi.ru":
        token_limit_field = "max_completion_tokens"
        reasoning_effort = reasoning_effort or "none"
    return {token_limit_field: max_tokens, **({"reasoning_effort": reasoning_effort} if reasoning_effort else {})}


class LlmClient:
    def __init__(self) -> None:
        self.base_url = (os.environ.get("LLM_BASE_URL") or "").strip().rstrip("/")
        self.api_key = (os.environ.get("LLM_API_KEY") or "").strip()
        self.model = (os.environ.get("LLM_MODEL") or "").strip() or None
        self.timeout = float(os.environ.get("LLM_TIMEOUT_SEC") or 45)
        self.temperature = float(os.environ.get("LLM_TEMPERATURE") or 0)
        self.max_tokens = int(os.environ.get("LLM_MAX_TOKENS") or 700)

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model)

    def chat(self, system: str, user: str, model: str | None = None) -> str:
        if not self.base_url:
            raise LlmError("LLM не настроена (LLM_BASE_URL / LLM_MODEL)")
        model = model or self.model
        body = {"model": model, "temperature": self.temperature,
                **completion_options(self.base_url, model, self.max_tokens),
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        for attempt in (1, 2):
            try:
                r = httpx.post(f"{self.base_url}/chat/completions", json=body, headers=headers, timeout=self.timeout)
            except httpx.TimeoutException as e:
                raise LlmError(f"LLM не ответила за {self.timeout} с") from e
            except httpx.HTTPError as e:
                raise LlmError(f"LLM недоступна: {e}") from e
            if (r.status_code == 429 or r.status_code >= 500) and attempt == 1:
                time.sleep(1)
                continue
            if r.status_code >= 400:
                raise LlmError(f"LLM API: HTTP {r.status_code}: {r.text[:300]}")
            try:
                content = r.json()["choices"][0]["message"]["content"] or ""
            except (ValueError, KeyError, IndexError, TypeError) as e:
                raise LlmError(f"LLM вернула неожиданный ответ: {r.text[:300]}") from e
            content = re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()  # рассуждающие модели
            if not content:
                raise LlmError("LLM вернула пустой ответ")
            return content
        raise LlmError("LLM недоступна")
