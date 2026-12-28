"""OpenAI provider, and the "any OpenAI-compatible endpoint" provider built on it.

Dùng cho 2 lựa chọn "kết nối AI riêng của khách": ``provider="openai"`` (khóa thật từ
platform.openai.com, KHÔNG phải gói ChatGPT Plus) và ``provider="openai_compatible"``
(``base_url`` tới một cổng tương thích OpenAI bất kỳ: OpenRouter, Together, tự host
vLLM/Ollama...). Cả hai dùng chung ``OpenAIProvider``, chỉ khác ``base_url``.
"""

from __future__ import annotations

from typing import Any

import openai

from .base import LLMError, LLMMessage, LLMProvider, LLMResult, LLMUsageInfo

_BILLING_WORDS = ("insufficient_quota", "billing", "exceeded your current quota")


def api_error(exc: Exception) -> LLMError:
    """Turn an SDK exception into an ``LLMError`` that keeps the real reason (see
    anthropic_provider.api_error: before 09/12/2026 a swallowed reason looked like a bug)."""
    if isinstance(exc, openai.APITimeoutError):
        return LLMError("OpenAI timeout", kind="connection", retryable=True)
    if isinstance(exc, openai.APIConnectionError):
        return LLMError("OpenAI connection error", kind="connection", retryable=True)
    status = getattr(exc, "status_code", None)
    body = getattr(exc, "body", None)
    message = ""
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict) and error.get("message"):
            message = " ".join(str(error["message"]).split())
    if not message:
        message = " ".join(str(getattr(exc, "message", "") or exc).split())
    message = message[:300]
    text = f"OpenAI API error {status}: {message}" if status else f"OpenAI error: {message}"
    code = (body or {}).get("error", {}).get("code", "") if isinstance(body, dict) else ""
    lowered = f"{message.lower()} {code}"
    if isinstance(exc, openai.AuthenticationError) or status == 401:
        return LLMError(text, kind="auth")
    if any(word in lowered for word in _BILLING_WORDS):
        return LLMError(text, kind="billing")
    if isinstance(exc, openai.PermissionDeniedError) or status == 403:
        return LLMError(text, kind="auth")
    if isinstance(exc, openai.NotFoundError) or status == 404:
        return LLMError(text, kind="model")
    if isinstance(exc, openai.RateLimitError) or status == 429:
        return LLMError(text, kind="rate_limit", retryable=True)
    if isinstance(exc, openai.InternalServerError) or (status and status >= 500):
        return LLMError(text, kind="overloaded", retryable=True)
    if isinstance(exc, openai.BadRequestError) or status == 400:
        return LLMError(text, kind="bad_request")
    return LLMError(text)


class OpenAIProvider(LLMProvider):
    """Chat Completions API. No server-side web search (``search_web`` raises, base default)."""

    name = "openai"

    def __init__(
        self,
        api_key: str | None,
        default_model: str,
        *,
        base_url: str | None = None,
        client: Any = None,
        max_retries: int = 2,
        timeout: float = 60.0,
    ):
        if client is None:
            if not api_key:
                raise LLMError("Thiếu khóa API OpenAI", kind="auth")
            kwargs: dict[str, Any] = {
                "api_key": api_key,
                "max_retries": max_retries,
                "timeout": timeout,
            }
            if base_url:
                kwargs["base_url"] = base_url
            client = openai.OpenAI(**kwargs)
        self.client = client
        self.default_model = default_model
        if base_url:
            # "Cổng tương thích OpenAI bất kỳ" (khách tự chịu trách nhiệm điều khoản nơi đó).
            self.name = "openai_compatible"

    @staticmethod
    def _message(m: LLMMessage) -> dict:
        if not m.images:
            return {"role": m.role, "content": m.content}
        parts: list[dict] = [{"type": "text", "text": m.content}]
        for image in m.images:
            parts.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{image.media_type};base64,{image.data}"},
                }
            )
        return {"role": m.role, "content": parts}

    def generate(
        self,
        messages: list[LLMMessage],
        system: str | None = None,
        max_tokens: int = 1024,
        *,
        model: str | None = None,
        cacheable_system: str | None = None,
        json_schema: dict | None = None,
        effort: str | None = None,
        thinking: str | None = None,
    ) -> LLMResult:
        model_id = model or self.default_model
        chat: list[dict] = []
        system_text = "\n\n".join(s for s in (cacheable_system, system) if s)
        if system_text:
            chat.append({"role": "system", "content": system_text})
        chat += [self._message(m) for m in messages]
        params: dict[str, Any] = {
            "model": model_id,
            "messages": chat,
            "max_completion_tokens": max_tokens,
        }
        if json_schema:
            params["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "reply", "schema": json_schema, "strict": True},
            }
        try:
            response = self.client.chat.completions.create(**params)
        except openai.APIError as exc:
            raise api_error(exc) from exc

        choice = response.choices[0]
        usage = response.usage
        details = getattr(usage, "prompt_tokens_details", None)
        cached = getattr(details, "cached_tokens", 0) or 0 if details else 0
        return LLMResult(
            text=choice.message.content or "",
            model=response.model,
            provider=self.name,
            stop_reason=choice.finish_reason or "",
            usage=LLMUsageInfo(
                input_tokens=(usage.prompt_tokens if usage else 0) or 0,
                output_tokens=(usage.completion_tokens if usage else 0) or 0,
                cache_read_input_tokens=cached,
            ),
        )
