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
    pass


class LLMBillingError(LLMError):
    """The provider refused the call because the account has no credit left.

    Not transient: every call fails until the owner tops up, so it is reported loudly."""


# Lower-case phrases of the provider's "out of credit" refusal (Anthropic answers 400
# "Your credit balance is too low ... Plans & Billing"; seen 09/12/2026).
BILLING_MARKERS = ("credit balance", "plans & billing")


def is_billing_error(error: str) -> bool:
    """True when an LLM error text says the API account has run out of credit."""
    text = (error or "").lower()
    return any(marker in text for marker in BILLING_MARKERS)


class LLMProvider(ABC):
    name: str = ""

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
    ) -> LLMResult:
        """Generate a reply.

        ``cacheable_system`` is the stable part of the system prompt (owner profile, style);
        providers that support prompt caching cache it, ``system`` holds the volatile part.
        ``json_schema`` asks for a JSON object matching the schema (``LLMResult.text`` is
        then the JSON document). ``effort`` = low | medium | high (provider hint).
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
