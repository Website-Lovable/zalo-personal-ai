"""Bổ sung V5.5 (anh Sơn, 08/12/2026): the AI looks facts up on the web by itself.

Asked "Học viện AI ở đâu, ai là chủ tịch, ai là giám đốc kinh doanh", the AI could only say it
had no data. The owner wants it to find public facts (organisations, public people, addresses,
events, products) itself instead of being told each one. The reply model asks for a lookup in
the ``web_query`` field; this module runs one server-side web search (LLMProvider.search_web),
keeps only what the pages state, with the pages listed, and the reply is written again with
those facts. Results are cached and each tenant has a daily cap, so a chat cannot run up cost.

Bộ não V5.6 (anh Sơn chose phương án A, 08/12/2026): the lookup runs on the cheap model
(AI_WEB_SEARCH_MODEL, Haiku 5.5) with at most 2 searches, stable facts are cached 7 days and
prices/news 6 hours, and the caps are per contact per day and per tenant per month by plan. The
owner's own knowledge and website (prompt, apps/ai_engine/knowledge.py) come before any search.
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


def research_system() -> str:
    """RESEARCH_SYSTEM plus the search budget. Measured on SONNGUYEN (08/12): Haiku used its 2
    searches, tried a third and answered 'not found' although the pages it had held the
    answer, so it is told to answer from what it already found."""
    uses = settings.AI_WEB_SEARCH_MAX_USES
    return (
        f"{RESEARCH_SYSTEM} You have at most {uses} searches: make the first one count (the "
        "exact names plus what is asked, in Vietnamese). When the searches are used up, "
        "answer from the results you already have; never say nothing was found when a "
        "result you read states the fact."
    )


def is_not_found(text: str) -> bool:
    """The researcher's 'nothing reliable' answer, however it is worded."""
    norm = unicodedata.normalize("NFC", (text or "").strip()).lower()
    return not norm or norm.startswith(("không tìm thấy", "chưa tìm thấy", "không có thông tin"))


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


# Questions whose answer changes within hours (prices, news, weather, schedules, scores) are
# cached for AI_WEB_SEARCH_FRESH_CACHE_SECONDS; anything else (where, who leads, what it is)
# for AI_WEB_SEARCH_CACHE_SECONDS (bộ não V5.6).
_FRESH = re.compile(
    r"\b(giá|gia ca|tỷ giá|tỉ giá|hôm nay|hôm qua|ngày mai|tuần này|mới nhất|tin tức|tin mới|"
    r"thời tiết|lịch|khuyến mãi|kết quả|tỷ số|tỉ số|xổ số|chứng khoán|cổ phiếu|vàng|"
    r"bây giờ|hiện nay|hiện tại|today|price|news|weather)\b",
    re.IGNORECASE,
)


def cache_seconds(query: str) -> int:
    if _FRESH.search(query):
        return settings.AI_WEB_SEARCH_FRESH_CACHE_SECONDS
    return settings.AI_WEB_SEARCH_CACHE_SECONDS


def monthly_limit(tenant) -> int:
    limits = settings.AI_WEB_SEARCH_MONTHLY_LIMITS
    return limits.get(tenant.subscription_tier, limits.get("basic", 100))


def _budget_keys(tenant, contact) -> list[tuple[str, int, int]]:
    """(cache key, cap, ttl) of every counter one lookup spends: the contact today, the tenant
    today, the tenant this month."""
    today = timezone.localdate()
    keys = [
        (
            f"websearch:count:{tenant.pk}:{today.isoformat()}",
            settings.AI_WEB_SEARCH_DAILY_LIMIT,
            26 * 3600,
        ),
        (f"websearch:month:{tenant.pk}:{today:%Y-%m}", monthly_limit(tenant), 32 * 24 * 3600),
    ]
    if contact is not None:
        keys.insert(
            0,
            (
                f"websearch:contact:{tenant.pk}:{contact.pk}:{today.isoformat()}",
                settings.AI_WEB_SEARCH_CONTACT_DAILY_LIMIT,
                26 * 3600,
            ),
        )
    return keys


def usage(tenant) -> dict:
    """Lookups spent today and this month, with the caps (for the owner's dashboard)."""
    day, month = _budget_keys(tenant, None)
    return {
        "today": cache.get(day[0], 0),
        "daily_limit": day[1],
        "month": cache.get(month[0], 0),
        "monthly_limit": month[1],
    }


def _take_budget(tenant, contact=None) -> bool:
    """Spend one lookup on every counter, or none when any of them is used up."""
    keys = _budget_keys(tenant, contact)
    if any(cache.get(key, 0) >= cap for key, cap, _ in keys):
        return False
    for key, _, ttl in keys:
        cache.add(key, 0, timeout=ttl)
        try:
            cache.incr(key)
        except ValueError:  # expired between add and incr
            cache.set(key, 1, timeout=ttl)
    return True


def lookup(tenant, query: str, context: str = "", contact=None) -> dict | None:
    """``{"query", "text", "sources": [[url, title], ...], "cached"}`` or None.

    None when the lookup is switched off, over a cap (contact/day, tenant/day, tenant/month by
    plan), or failed: the reply then goes on without web facts, as before."""
    query = clean_query(query)
    if not enabled() or len(query) < 3:
        return None
    key = _key(query, context)
    hit = cache.get(key)
    if hit:
        return {**hit, "cached": True}
    if not _take_budget(tenant, contact):
        logger.info("web search cap reached for tenant %s", tenant.pk)
        return None
    try:
        question = query
        if context:
            question += f"\n\nWho is asking (to pick the right organisation): {context}"
        answer: WebAnswer = get_llm_provider("main").search_web(
            question,
            system=research_system(),
            max_uses=settings.AI_WEB_SEARCH_MAX_USES,
            model=settings.AI_WEB_SEARCH_MODEL or None,
        )
    except LLMError:
        logger.warning("web search failed", exc_info=True)
        return None
    if answer.result is not None:
        record_usage(tenant, answer.result, purpose="web_search")
    text = (answer.text or "").strip()
    found = {
        "query": query,
        "text": text[:1500],
        "sources": [[s.url, s.title] for s in answer.sources],
    }
    if is_not_found(text) or not found["sources"]:
        # Nothing found, or a claim with no page behind it (not a looked-up fact): no sources
        # are shown with it, and it is kept only briefly so the question can be tried again.
        found = {"query": query, "text": NOT_FOUND, "sources": []}
        cache.set(key, found, timeout=settings.AI_WEB_SEARCH_MISS_CACHE_SECONDS)
    else:
        cache.set(key, found, timeout=cache_seconds(query))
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
