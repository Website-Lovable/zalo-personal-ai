"""Anthropic Claude provider (Kickoff 4).

Enabled with LLM_PROVIDER=anthropic and ANTHROPIC_API_KEY in the server's .env.
- Stable system prefix (owner profile/style/rules) is sent with ``cache_control``.
- ``json_schema`` uses structured outputs (``output_config.format``).
- ``effort`` maps to ``output_config.effort``.
- On models that support it, the server-side refusal fallback is on by default
  (``LLM_REFUSAL_FALLBACK``): a request declined by the safety classifiers is re-run on a
  fallback model chosen by the API instead of failing.
"""

from __future__ import annotations

from typing import Any

import anthropic

from .base import LLMError, LLMMessage, LLMProvider, LLMResult, LLMUsageInfo

FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Model families that accept ``fallbacks: "default"`` (Haiku has no server-side fallback).
_FALLBACK_MODEL_PREFIXES = ("claude-sonnet-5-5", "claude-opus-5", "claude-fable-5")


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
                raise LLMError("ANTHROPIC_API_KEY is not set (use LLM_PROVIDER=mock until Phase 3)")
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
    ) -> LLMResult:
        model_id = model or self.default_model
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
        use_fallback = self.refusal_fallback and model_id.startswith(_FALLBACK_MODEL_PREFIXES)
        try:
            if use_fallback:
                response = self.client.beta.messages.create(
                    betas=[FALLBACK_BETA], fallbacks="default", **params
                )
            else:
                response = self.client.messages.create(**params)
        except anthropic.RateLimitError as exc:
            raise LLMError("Anthropic rate limit") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Anthropic API error {exc.status_code}") from exc
        except anthropic.APIConnectionError as exc:  # includes timeouts
            raise LLMError("Anthropic connection error") from exc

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
