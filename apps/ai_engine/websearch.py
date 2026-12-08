"""Bổ sung V5.5 (anh Sơn, 08/12/2026): the AI looks facts up on the web by itself.

Asked "Học viện AI ở đâu, ai là chủ tịch, ai là giám đốc kinh doanh", the AI could only say it
had no data. The owner wants it to find public facts (organisations, public people, addresses,
events, products) itself instead of being told each one. The reply model asks for a lookup in
the ``web_query`` field; this module runs one server-side web search (LLMProvider.search_web),
keeps only what the pages state, with the pages listed, and the reply is written again with
those facts. Results are cached and each tenant has a daily cap, so a chat cannot run up cost.
"""

from __future__ import annotations

import hashlib
import logging
import re
import unicodedata

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from . import safety
from .llm import get_llm_provider, record_usage
from .llm.base import LLMError, WebAnswer

logger = logging.getLogger(__name__)

NOT_FOUND = "Không tìm thấy thông tin đáng tin cậy."

RESEARCH_SYSTEM = (
    "You are a careful fact researcher for a Vietnamese Zalo assistant. Search the web for "
    "the question and answer in Vietnamese, in at most 6 short lines, with only facts that "
    "the pages you found state clearly. Prefer official websites, government registers and "
    "reputable news; for a person's role or a company's address, the organisation's own "
    "site or its registration comes first. Give the date of a fact when it can change "
    "(roles, prices, schedules). When sources disagree, say so. A short or common name "
    "('Học viện AI') can belong to several organisations: name the organisation each fact "
    "belongs to and never merge them. Never guess, never fill a "
    "gap from memory, and never add facts about private individuals. When the message gives "
    "who is asking (an owner and their work), the question is most likely about that "
    "owner's own organisation: search for it together with the owner's name first, answer "
    "about it, and say plainly what could not be confirmed for it; mention other "
    "organisations with the same name only briefly as different ones. If nothing reliable is "
    f"found, answer exactly: '{NOT_FOUND}'"
)

_SPACES = re.compile(r"\s+")


def enabled() -> bool:
    return bool(settings.AI_WEB_SEARCH_ENABLED)


def clean_query(query: str) -> str:
    """The query as sent to the web: masked personal data, one line, bounded length."""
    text = unicodedata.normalize("NFC", _SPACES.sub(" ", str(query or "")).strip())
    return safety.mask_sensitive(text)[: settings.AI_WEB_SEARCH_MAX_QUERY_CHARS]


def _key(query: str, context: str) -> str:
    digest = hashlib.sha256(f"{query}\n{context}".lower().encode()).hexdigest()[:32]
    return f"websearch:v2:{digest}"


def owner_context(tenant) -> str:
    """Who is asking, so a common name ('Học viện AI') resolves to the owner's own
    organisation: the owner's name and occupation from the profile, nothing private."""
    from .models import OwnerProfile
    from .prompt import _owner_name

    profile = OwnerProfile.objects.filter(tenant=tenant).first()
    parts = [_owner_name(tenant)]
    if profile and profile.occupation.strip():
        parts.append(profile.occupation.strip())
    return safety.mask_sensitive(", ".join(p for p in parts if p))[:200]


def _budget_key(tenant) -> str:
    return f"websearch:count:{tenant.pk}:{timezone.localdate().isoformat()}"


def _take_budget(tenant) -> bool:
    key = _budget_key(tenant)
    cache.add(key, 0, timeout=26 * 3600)
    try:
        used = cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.set(key, 1, timeout=26 * 3600)
        used = 1
    return used <= settings.AI_WEB_SEARCH_DAILY_LIMIT


def lookup(tenant, query: str, context: str = "") -> dict | None:
    """``{"query", "text", "sources": [[url, title], ...], "cached"}`` or None.

    None when the lookup is switched off, over the tenant's daily cap, or failed: the reply
    then goes on without web facts, as before."""
    query = clean_query(query)
    if not enabled() or len(query) < 3:
        return None
    key = _key(query, context)
    hit = cache.get(key)
    if hit:
        return {**hit, "cached": True}
    if not _take_budget(tenant):
        logger.info("web search daily cap reached for tenant %s", tenant.pk)
        return None
    try:
        question = query
        if context:
            question += f"\n\nWho is asking (to pick the right organisation): {context}"
        answer: WebAnswer = get_llm_provider("main").search_web(
            question,
            system=RESEARCH_SYSTEM,
            max_uses=settings.AI_WEB_SEARCH_MAX_USES,
        )
    except LLMError:
        logger.warning("web search failed", exc_info=True)
        return None
    if answer.result is not None:
        record_usage(tenant, answer.result, purpose="web_search")
    text = (answer.text or "").strip() or NOT_FOUND
    found = {
        "query": query,
        "text": text[:1500],
        "sources": [[s.url, s.title] for s in answer.sources],
    }
    if text != NOT_FOUND and not found["sources"]:
        # A claim with no page behind it is not a looked-up fact.
        found["text"] = NOT_FOUND
    cache.set(key, found, timeout=settings.AI_WEB_SEARCH_CACHE_SECONDS)
    return {**found, "cached": False}


def prompt_block(found: dict | None) -> str:
    """The facts as the reply model reads them on the second pass."""
    if found is None:
        return (
            "## Web lookup (bộ não V5.5)\nThe web lookup is not available right now. Say "
            "briefly, in the pronouns of this chat, that you have no reliable information on "
            "this yet; never guess. Leave 'web_query' empty."
        )
    lines = [
        "## Web lookup (bộ não V5.5)",
        f"Query: {found['query']}",
        "Result:",
        found["text"],
    ]
    if found["sources"]:
        lines.append("Sources:")
        lines += [f"- {title or url}: {url}" for url, title in found["sources"]]
    lines.append(
        "Use only these facts for this question, in the pronouns of this chat. If the result "
        f"is '{NOT_FOUND}', say you could not find reliable public information, without "
        "guessing. Do not search again now: leave 'web_query' empty."
    )
    return "\n".join(lines)
