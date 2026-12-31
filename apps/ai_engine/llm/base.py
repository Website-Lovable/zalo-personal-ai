"""LLM abstraction (Kickoff 4). The app never imports a vendor SDK outside this package."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class LLMImage:
    """An image shown to the model with a message (base64, e.g. ``image/jpeg``)."""

    media_type: str
    data: str


@dataclass(frozen=True)
class LLMMessage:
    role: Literal["user", "assistant"]
    content: str
    images: tuple[LLMImage, ...] = ()


@dataclass(frozen=True)
class LLMUsageInfo:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


@dataclass(frozen=True)
class LLMResult:
    text: str
    model: str
    provider: str
    stop_reason: str = ""
    usage: LLMUsageInfo = field(default_factory=LLMUsageInfo)

    @property
    def refused(self) -> bool:
        return self.stop_reason == "refusal"


@dataclass(frozen=True)
class WebSource:
    url: str
    title: str = ""


@dataclass(frozen=True)
class WebAnswer:
    """What a web lookup found: a short answer and the pages it came from."""

    text: str
    sources: tuple[WebSource, ...] = ()
    searches: int = 0
    result: LLMResult | None = None


class LLMError(Exception):
    """A failed model call.

    ``kind`` says why, so the owner sees a plain reason instead of "Lỗi gọi AI":
    billing (API credit used up), auth (bad key), model (unknown model id), bad_request,
    rate_limit, overloaded (5xx / 529), connection (network, timeout), other.
    ``retryable`` is True when the same call may work a little later (09/12/2026: the
    pipeline retries those before it hands the message to a person).
    """

    def __init__(self, message: str = "", *, kind: str = "other", retryable: bool = False):
        super().__init__(message)
        self.kind = kind
        self.retryable = retryable


class LLMProvider(ABC):
    name: str = ""
    default_model: str = ""
    # True on a tenant's own key with its own model: callers name the platform's Claude models
    # (routing, format fix), which such a key must not be asked for.
    pinned_model: bool = False

    def model_for(self, requested: str | None) -> str:
        if self.pinned_model:
            return self.default_model
        return requested or self.default_model

    @abstractmethod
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
        """Generate a reply.

        ``cacheable_system`` is the stable part of the system prompt (owner profile, style);
        providers that support prompt caching cache it, ``system`` holds the volatile part.
        ``json_schema`` asks for a JSON object matching the schema (``LLMResult.text`` is
        then the JSON document). ``effort`` = low | medium | high (provider hint).
        ``thinking`` = "disabled" turns model thinking off where the model allows it.
        """

    def search_web(
        self,
        question: str,
        *,
        system: str,
        max_uses: int = 3,
        max_tokens: int = 2048,
        model: str | None = None,
    ) -> WebAnswer:
        """Answer ``question`` from a live web search (bộ não V5.5). Providers without a
        web search tool raise ``LLMError``."""
        raise LLMError(f"{self.name or 'provider'} has no web search")
