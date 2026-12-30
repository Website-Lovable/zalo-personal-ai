"""Free trial of a paid plan: try first, pay only when it turns out to be useful.

A trial is an ordinary paid period that nobody paid for, so it reuses the bookkeeping of
``services`` (``tenant.settings["billing"]``: plan, paid_until, auto_expire) plus two keys:
    trial             True while the running period is the trial
    trial_started_at  set once and never removed: one trial per tenant

No card is asked and nothing is ever charged by itself. The hourly housekeeping task reminds the
owner before the end and then moves the tenant back to the free Base plan; data is kept.
"""

from __future__ import annotations

import math
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Tenant
from common.audit import log_action
from common.limits import TIER_DISPLAY

from . import trial_claims


class TrialNotAvailable(Exception):
    """Shown to the owner as is (Vietnamese)."""


def _unavailable_reason(tenant) -> str:
    from .services import billing_info

    info = billing_info(tenant)
    if settings.SIGNUP_TRIAL_DAYS <= 0:
        return "Hiện chưa có chương trình dùng thử."
    if info.get("trial_started_at"):
        return "Mỗi tài khoản chỉ được dùng thử một lần."
    if info.get("last_order") or tenant.subscription_tier != Tenant.Tier.BASIC:
        return "Chỉ tài khoản đang ở gói Base và chưa từng trả phí mới được dùng thử."
    if trial_claims.already_claimed(tenant):
        return "Email hoặc số điện thoại này đã được dùng thử trước đây."
    return ""


def is_active(tenant) -> bool:
    from .services import billing_info

    info = billing_info(tenant)
    return bool(
        info.get("trial")
        and info.get("auto_expire")
        and tenant.subscription_tier == info.get("plan")
    )


def state(tenant) -> dict:
    """What the UI needs: offer a trial, show the days left, or say nothing."""
    from .services import paid_until

    active = is_active(tenant)
    until = paid_until(tenant) if active else None
    left = 0
    if until:
        left = max(0, math.ceil((until - timezone.now()).total_seconds() / 86400))
    tier = tenant.subscription_tier if active else settings.SIGNUP_TRIAL_TIER
    return {
        "active": active,
        "available": not _unavailable_reason(tenant),
        "days": settings.SIGNUP_TRIAL_DAYS,
        "tier": tier,
        "tier_name": TIER_DISPLAY.get(tier, tier),
        "ends_at": until.isoformat() if until else None,
        "days_left": left if active else None,
    }


def start(tenant, *, user=None, request=None, origin: str = "account") -> Tenant:
    """Switch ``tenant`` to the trial plan. Raises TrialNotAvailable when it may not."""
    from .services import billing_info

    with transaction.atomic():
        locked = Tenant.objects.select_for_update().get(pk=tenant.pk)
        reason = _unavailable_reason(locked)
        if reason:
            raise TrialNotAvailable(reason)
        now = timezone.now()
        until = now + timedelta(days=settings.SIGNUP_TRIAL_DAYS)
        info = billing_info(locked)
        info.update(
            plan=settings.SIGNUP_TRIAL_TIER,
            paid_until=until.isoformat(),
            auto_expire=True,
            trial=True,
            gift=False,
            trial_started_at=now.isoformat(),
            reminded_for=None,
        )
        locked.subscription_tier = settings.SIGNUP_TRIAL_TIER
        locked.settings = {**(locked.settings or {}), "billing": info}
        locked.save(update_fields=["subscription_tier", "settings", "updated_at"])
        trial_claims.record(locked)
        log_action(
            "tenant.trial_started",
            tenant=locked,
            user=user,
            obj=locked,
            changes={
                "tier": settings.SIGNUP_TRIAL_TIER,
                "days": settings.SIGNUP_TRIAL_DAYS,
                "ends_at": until.isoformat(),
                "origin": origin,
            },
            request=request,
        )
    return locked


def start_for_new_signup(tenant, *, user, request=None) -> None:
    """Called when a self-signup account becomes usable. Never blocks the signup."""
    try:
        start(tenant, user=user, request=request, origin="signup")
    except TrialNotAvailable:
        return
    tenant.refresh_from_db()
