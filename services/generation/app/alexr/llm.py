import asyncio
import json
import logging
import os
from collections import deque

import httpx

from .admission import setting
from .tokens import token_counter

log = logging.getLogger("generation.llm")


def completion_options(base_url: str, model: str | None, max_tokens: int,
                       token_limit_field: str = "max_tokens", reasoning_effort: str = "") -> dict:
    if model in {"openai/gpt-6-luna", "gpt-6-luna"} and httpx.URL(base_url).host == "api.proxyapi.ru":
        token_limit_field = "max_completion_tokens"
        reasoning_effort = reasoning_effort or "none"
    return {token_limit_field: max_tokens, **({"reasoning_effort": reasoning_effort} if reasoning_effort else {})}


class LlmError(Exception):
    def __init__(self, message, reason="verification"):
        super().__init__(message)
        self.reason = reason


class ProviderLimits:
    def __init__(self):
        self.rate = setting("LLM_REQUESTS_PER_MINUTE", 30)
        self.quota = setting("LLM_REQUESTS_PER_DAY", 0, 0)
        self.threshold = setting("CIRCUIT_BREAKER_FAILURE_THRESHOLD", 5, 0)
        self.recovery = setting("CIRCUIT_BREAKER_RECOVERY_SECONDS", 30.0, 0.001)
        self.minute, self.day = deque(), deque()
        self.failures = self.epoch = 0
        self.open_until = 0.0
        self.probing = False
        self.prompt_tokens = self.completion_tokens = 0

    def start(self, now):
        if self.probing or now < self.open_until:
            raise LlmError("LLM временно недоступна.", "circuit_open")
        for entries, limit, window in ((self.minute, self.rate, 60), (self.day, self.quota, 86400)):
            while entries and entries[0] <= now - window:
                entries.popleft()
            if limit and len(entries) >= limit:
                raise LlmError("Исчерпана квота запросов LLM.", "quota")
        self.minute.append(now)
        if self.quota:
            self.day.append(now)
        self.probing = bool(self.open_until)
        if self.probing:
            log.info("circuit=HALF_OPEN")
        return self.epoch, self.probing

    def finish(self, ticket, failed, now):
        epoch, probe = ticket
        if epoch != self.epoch or not self.threshold:
            return
        if probe:
            self.probing = False
        if failed is None:
            return
        self.failures = self.failures + 1 if failed else 0
        if failed and (probe or self.failures >= self.threshold):
            self.open_until = now + self.recovery
            self.epoch += 1
            log.warning("circuit=OPEN")
        elif probe:
            self.open_until = 0
            log.info("circuit=CLOSED")

    def record_usage(self, payload):
        usage = payload.get("usage")
        if not isinstance(usage, dict):
            return
        counts = [usage.get(key) for key in ("prompt_tokens", "completion_tokens")]
        prompt, completion = (n if type(n) is int and 0 <= n < 2**31 else 0 for n in counts)
        self.prompt_tokens += prompt
        self.completion_tokens += completion
        log.info("llm_usage prompt_tokens=%d completion_tokens=%d total_prompt=%d total_completion=%d",
                 prompt, completion, self.prompt_tokens, self.completion_tokens)


class LlmClient:
    def __init__(self) -> None:
        self.base_url = (os.environ.get("LLM_BASE_URL") or "").strip().rstrip("/")
        self.api_key = (os.environ.get("LLM_API_KEY") or "").strip()
        self.model = (os.environ.get("LLM_MODEL") or "").strip() or None
        self.timeout = min(setting("LLM_TIMEOUT_SEC", 25.0, 0.001), 49)
        self.temperature = setting("LLM_TEMPERATURE", 0.0, 0)
        # seed — повторяемость ответов (у OpenAI «по возможности»); пусто/off — не передавать
        seed = (os.environ.get("LLM_SEED") or "42").strip().lower()
        self.seed = None if seed in {"off", "none", "false"} else setting("LLM_SEED", 42, 0)
        self.max_tokens = setting("LLM_MAX_TOKENS", 512)
        self.token_limit_field = (os.environ.get("LLM_TOKEN_LIMIT_FIELD") or "max_tokens").strip()
        self.context_tokens = setting("LLM_CONTEXT_TOKENS", 8192)
        self.response_format = (os.environ.get("LLM_RESPONSE_FORMAT") or "json_schema").strip()
        self.reasoning_effort = (os.environ.get("LLM_REASONING_EFFORT") or "").strip()
        models = (os.environ.get("LLM_ALLOWED_MODELS") or "").split(",")
        self.models = {model.strip() for model in models if model.strip()} | {self.model}
        self.max_response = setting("LLM_MAX_RESPONSE_BYTES", 131072)
        self.limits = ProviderLimits()
        if (self.response_format not in {"json_schema", "text"}
                or self.token_limit_field not in {"max_tokens", "max_completion_tokens"}
                or self.context_tokens <= self.max_tokens + 256):
            raise ValueError("Некорректные параметры генерации.")
        tokenizer = (os.environ.get("LLM_TOKENIZER") or "").strip()
        self.counters = {m: token_counter(m, tokenizer if m == self.model else "")
                         for m in self.models if m and self.configured}

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model)

    def request_body(self, model: str, system: str, schema: dict) -> dict:
        if model not in self.models:
            raise LlmError("Модель не разрешена для Generation.", "model_policy")
        body = {"model": model, "temperature": self.temperature,
                **({"seed": self.seed} if self.seed is not None else {}),
                **completion_options(self.base_url, model, self.max_tokens,
                                     self.token_limit_field, self.reasoning_effort),
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": ""}]}
        if self.response_format == "json_schema":
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "grounded_answer", "strict": True, "schema": schema}}
        return body

    async def chat(self, body: dict, deadline: float) -> str:
        clock = asyncio.get_running_loop().time
        ticket = None
        failed = None
        try:
            url = httpx.URL(self.base_url)
            if (not self.configured or url.scheme not in {"http", "https"} or not url.host
                    or url.userinfo or url.query or url.fragment):
                raise LlmError("Проверьте LLM_BASE_URL и LLM_MODEL.", "configuration")
            headers = {"Accept-Encoding": "identity"}
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            if deadline <= clock():
                raise LlmError("Истекло время ожидания LLM.", "llm_timeout")
            ticket = self.limits.start(clock())
            async with asyncio.timeout_at(deadline):
                async with httpx.AsyncClient(timeout=None) as client:
                    async with client.stream("POST", f"{self.base_url}/chat/completions", json=body, headers=headers) as response:
                        code = response.status_code
                        if not response.is_success:
                            failed = code == 429 or code >= 500
                            raise LlmError(f"LLM API: HTTP {code}.", f"http_{code}")
                        data = await self.read_reply(response)
                self.limits.record_usage(data)
                choice = data["choices"][0]
                failed = False
                if choice.get("finish_reason") == "length":
                    raise LlmError("LLM достигла лимита ответа.")
                content = choice["message"]["content"]
                if not isinstance(content, str) or not content.strip():
                    raise LlmError("LLM вернула пустой ответ.")
                text = content.strip()
                if self.response_format == "text" and not text.startswith("{") and "</think>" in text:
                    text = text.rpartition("</think>")[2].strip()
                return text
        except (TimeoutError, httpx.TimeoutException) as e:
            failed = True
            raise LlmError("Истекло время ожидания LLM.", "llm_timeout") from e
        except httpx.RequestError as e:
            failed = True
            raise LlmError("Не удалось подключиться к LLM.", "transport") from e
        except (AttributeError, KeyError, TypeError, IndexError, ValueError, RecursionError, httpx.InvalidURL) as e:
            failed = ticket is not None
            raise LlmError("Некорректный ответ LLM API или адрес провайдера.", "protocol") from e
        finally:
            if ticket is not None:
                self.limits.finish(ticket, failed, clock())

    async def read_reply(self, response):
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise LlmError("Неподдерживаемое сжатие ответа LLM.", "protocol")
        data = bytearray()
        async for part in response.aiter_bytes(chunk_size=8192):
            if len(data) + len(part) > self.max_response:
                raise LlmError("Ответ LLM превышает лимит размера.", "response_limit")
            data.extend(part)
        return json.loads(data)
