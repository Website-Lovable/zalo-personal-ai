"""Anthropic Claude provider (Kickoff 4).

Enabled with LLM_PROVIDER=anthropic and ANTHROPIC_API_KEY in the server's .env.
- Stable system prefix (owner profile/style/rules) is sent with ``cache_control``.
- ``json_schema`` uses structured outputs (``output_config.format``).
- ``effort`` maps to ``output_config.effort``; ``thinking="disabled"`` turns thinking off.
- On models that support it, the server-side refusal fallback is on by default
  (``LLM_REFUSAL_FALLBACK``): a request declined by the safety classifiers is re-run on a
  fallback model chosen by the API instead of failing.
"""

from __future__ import annotations

from typing import Any

import anthropic

from .base import (
    LLMError,
    LLMMessage,
    LLMProvider,
    LLMResult,
    LLMUsageInfo,
    WebAnswer,
    WebSource,
)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Server-side web search with dynamic filtering (Claude 4.6 and later).
WEB_SEARCH_TOOL = "web_search_20260318"
# A paused server-side search loop is resumed at most this many times.
_MAX_RESUMES = 2
# Model families that accept ``fallbacks: "default"`` (Haiku has no server-side fallback).
_FALLBACK_MODEL_PREFIXES = ("claude-sonnet-5-5", "claude-opus-5", "claude-fable-5")


_BILLING_WORDS = ("credit balance", "billing", "purchase credits", "spend limit")


def _api_message(exc: Exception) -> str:
    """The API's own explanation (``error.message`` of the body), else the SDK message."""
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict) and error.get("message"):
            return " ".join(str(error["message"]).split())
    return " ".join(str(getattr(exc, "message", "") or exc).split())


def api_error(exc: Exception) -> LLMError:
    """Turn an SDK exception into an ``LLMError`` that keeps the real reason.

    Before 09/12/2026 only "Anthropic API error 400" was kept, so an empty credit balance
    looked like a code bug ("Lỗi gọi AI") and nobody knew to top up.
    """
    if isinstance(exc, anthropic.APIConnectionError):  # includes timeouts
        return LLMError("Anthropic connection error", kind="connection", retryable=True)
    status = getattr(exc, "status_code", None)
    message = _api_message(exc)[:300]
    text = f"Anthropic API error {status}: {message}" if status else f"Anthropic error: {message}"
    lowered = message.lower()
    if any(word in lowered for word in _BILLING_WORDS):
        return LLMError(text, kind="billing")
    if status in (401, 403):
        return LLMError(text, kind="auth")
    if status == 404:
        return LLMError(text, kind="model")
    if status == 429:
        return LLMError(text, kind="rate_limit", retryable=True)
    if status in (408, 409) or (status and status >= 500):
        return LLMError(text, kind="overloaded", retryable=True)
    if status == 400:
        return LLMError(text, kind="bad_request")
    return LLMError(text)


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(
        self,
        api_key: str | None,
        default_model: str,
        *,
        client: Any = None,
        http_client: Any = None,
        max_retries: int = 2,
        timeout: float = 60.0,
        refusal_fallback: bool = True,
    ):
        if client is None:
            if not api_key:
                raise LLMError(
                    "ANTHROPIC_API_KEY is not set (use LLM_PROVIDER=mock until Phase 3)",
                    kind="auth",
                )
            kwargs: dict[str, Any] = {
                "api_key": api_key,
                "max_retries": max_retries,
                "timeout": timeout,
            }
            if http_client is not None:
                kwargs["http_client"] = http_client
            client = anthropic.Anthropic(**kwargs)
        self.client = client
        self.default_model = default_model
        self.refusal_fallback = refusal_fallback

    @staticmethod
    def _system_blocks(system: str | None, cacheable_system: str | None) -> list[dict]:
        blocks: list[dict] = []
        if cacheable_system:
            # Stable prefix (profile/style) first so it can be served from the prompt cache.
            blocks.append(
                {"type": "text", "text": cacheable_system, "cache_control": {"type": "ephemeral"}}
            )
        if system:
            blocks.append({"type": "text", "text": system})
        return blocks

    @staticmethod
    def _message(m: LLMMessage) -> dict:
        if not m.images:
            return {"role": m.role, "content": m.content}
        blocks: list[dict] = [
            {
                "type": "image",
                "source": {"type": "base64", "media_type": i.media_type, "data": i.data},
            }
            for i in m.images
        ]
        blocks.append({"type": "text", "text": m.content})
        return {"role": m.role, "content": blocks}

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
        model_id = self.model_for(model)
        if self.pinned_model:
            # effort/thinking are tuned to the platform's models; an older or different model
            # picked by the tenant may refuse them. "Kiểm tra kết nối" does not send them either.
            effort = thinking = None
        params: dict[str, Any] = {
            "model": model_id,
            "max_tokens": max_tokens,
            "messages": [self._message(m) for m in messages],
        }
        blocks = self._system_blocks(system, cacheable_system)
        if blocks:
            params["system"] = blocks
        output_config: dict[str, Any] = {}
        if json_schema:
            output_config["format"] = {"type": "json_schema", "schema": json_schema}
        if effort:
            output_config["effort"] = effort
        if output_config:
            params["output_config"] = output_config
        if thinking:
            # Haiku 5.5 accepts "disabled" at effort high or below (cost plan 13/12/2026).
            params["thinking"] = {"type": thinking}
        use_fallback = self.refusal_fallback and model_id.startswith(_FALLBACK_MODEL_PREFIXES)
        try:
            if use_fallback:
                response = self.client.beta.messages.create(
                    betas=[FALLBACK_BETA], fallbacks="default", **params
                )
            else:
                response = self.client.messages.create(**params)
        except anthropic.APIError as exc:
            raise api_error(exc) from exc

        text = "".join(block.text for block in response.content if block.type == "text")
        usage = response.usage
        return LLMResult(
            text=text,
            model=response.model,
            provider=self.name,
            stop_reason=response.stop_reason or "",
            usage=LLMUsageInfo(
                input_tokens=usage.input_tokens or 0,
                output_tokens=usage.output_tokens or 0,
                cache_read_input_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
                cache_creation_input_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
            ),
        )

    @staticmethod
    def _usage(usage) -> LLMUsageInfo:
        return LLMUsageInfo(
            input_tokens=getattr(usage, "input_tokens", 0) or 0,
            output_tokens=getattr(usage, "output_tokens", 0) or 0,
            cache_read_input_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
            cache_creation_input_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
        )

    def search_web(
        self,
        question: str,
        *,
        system: str,
        max_uses: int = 3,
        max_tokens: int = 2048,
        model: str | None = None,
    ) -> WebAnswer:
        """One request with the server-side web search tool; ``pause_turn`` is resumed."""
        tool = {
            "type": WEB_SEARCH_TOOL,
            "name": "web_search",
            "max_uses": max_uses,
            # The API refuses country "VN" (400 "Country code VN is not supported"); the
            # Vietnamese timezone alone still points the search at Vietnam.
            "user_location": {"type": "approximate", "timezone": "Asia/Ho_Chi_Minh"},
        }
        messages: list[dict] = [{"role": "user", "content": question}]
        params: dict[str, Any] = {
            "model": model or self.default_model,
            "max_tokens": max_tokens,
            "system": system,
            "tools": [tool],
            "output_config": {"effort": "low"},
        }
        blocks: list = []
        totals = [0, 0, 0, 0]
        model = params["model"]
        stop = ""
        container = None
        try:
            for _ in range(_MAX_RESUMES + 1):
                extra = {"container": container} if container else {}
                response = self.client.messages.create(messages=messages, **params, **extra)
                model, stop = response.model, response.stop_reason or ""
                blocks += list(response.content)
                usage = self._usage(response.usage)
                totals = [
                    totals[0] + usage.input_tokens,
                    totals[1] + usage.output_tokens,
                    totals[2] + usage.cache_read_input_tokens,
                    totals[3] + usage.cache_creation_input_tokens,
                ]
                found = getattr(response, "container", None)
                container = getattr(found, "id", None) or container
                if stop != "pause_turn":
                    break
                messages.append({"role": "assistant", "content": response.content})
        except anthropic.APIError as exc:
            raise api_error(exc) from exc

        text = "".join(b.text for b in blocks if b.type == "text").strip()
        sources: dict[str, WebSource] = {}
        searches = 0
        for block in blocks:
            if block.type == "web_search_tool_result":
                searches += 1
            for cite in getattr(block, "citations", None) or []:
                url = getattr(cite, "url", "") or ""
                if url and url not in sources:
                    sources[url] = WebSource(url, getattr(cite, "title", "") or "")
        if not sources:
            # No citations: fall back to the result pages the search returned.
            for block in blocks:
                content = getattr(block, "content", None)
                if block.type == "web_search_tool_result" and isinstance(content, list):
                    for item in content[:5]:
                        url = getattr(item, "url", "") or ""
                        if url and url not in sources:
                            sources[url] = WebSource(url, getattr(item, "title", "") or "")
        result = LLMResult(
            text=text,
            model=model,
            provider=self.name,
            stop_reason=stop,
            usage=LLMUsageInfo(*totals),
        )
        return WebAnswer(text, tuple(sources.values())[:5], searches, result)
