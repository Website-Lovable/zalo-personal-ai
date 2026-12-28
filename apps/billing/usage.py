"""AI turn quota per tenant per plan ("Giới hạn lượt AI theo gói mua", 28/12/2026).

A "lượt AI" (AI turn) is one :class:`~apps.ai_engine.models.LLMUsage` row whose ``purpose``
is in :data:`COUNTED_PURPOSES`:

* ``reply`` — one 1-1 Zalo reply draft (text, photo or voice message: vision and the
  transcribed text are just more input to the same call, not a separate turn).
* ``group_reply`` — one Zalo group reply draft.

A turn that also asks a live web lookup (``reply_web``) or gets its poem/format fixed by a
second model call (``apps/ai_engine/poetry.py``, ``apps/ai_engine/style.py``) or triggers a
background memory update (``purpose="memory"``) is still one turn: those extra calls ride on
the cost of the turn that started them and are not counted again. Voice messages are
transcribed by a different provider (Groq Whisper), never Claude, so that cost is not in this
count either — a tenant that uses only voice looks cheaper here than it really is.

Only turns on the platform's own Claude key count against the quota (``LLMUsage.key_source
== "platform"``, the default today). A turn billed straight to the tenant's own AI account
key, through the BYOK API gateway another thread is building, is not ours to cap.

Counted against the current calendar month in the tenant's own local time zone, the same
clock for every plan (not the OnePay paid period, which can start any day of the month).
``common.limits.get_limits()`` gives the cap: ``TIER_LIMITS[tier]["max_ai_turns_month"]``,
overridable per tenant via ``tenant.settings["limits"]["max_ai_turns_month"]``
(``None`` = unlimited) exactly like every other plan limit.
"""

from __future__ import annotations

from datetime import datetime

from django.utils import timezone

from common.limits import TIER_DISPLAY, get_limits

COUNTED_PURPOSES = ("reply", "group_reply")


def period_start(now=None) -> datetime:
    """Start of the current calendar month, tenant's local time zone."""
    local = timezone.localtime(now or timezone.now())
    return local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def turns_used(tenant, now=None) -> int:
    from apps.ai_engine.models import LLMUsage

    return LLMUsage.objects.filter(
        tenant=tenant,
        purpose__in=COUNTED_PURPOSES,
        key_source="platform",
        created_at__gte=period_start(now),
    ).count()


def turn_limit(tenant) -> int | None:
    """``None`` = no cap for this tenant."""
    return get_limits(tenant).get("max_ai_turns_month")


def over_limit(tenant, now=None) -> bool:
    limit = turn_limit(tenant)
    if limit is None:
        return False
    return turns_used(tenant, now) >= limit


def state(tenant, now=None) -> dict:
    """What the UI needs: used, limit (None = unlimited), remaining, whether it is reached."""
    used = turns_used(tenant, now)
    limit = turn_limit(tenant)
    tier = tenant.subscription_tier
    return {
        "used": used,
        "limit": limit,
        "remaining": None if limit is None else max(0, limit - used),
        "over": limit is not None and used >= limit,
        "period_start": period_start(now).isoformat(),
        "tier_name": TIER_DISPLAY.get(tier, tier),
    }
