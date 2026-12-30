"""Time limit on the free Base plan ("miễn phí 1 tháng").

Off unless the operator sets a number of days. When the time is up the AI stops replying on its
own (checker.skip_reason); the account still logs in, answers by hand and keeps every record,
and buying any plan lifts the pause at once. The days are counted from sign-up. Accounts that
existed before the limit was switched on are left alone unless the operator opted them in, and
then their days start when they were opted in. The platform operator's own tenant is exempt.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import Tenant, User

from .models import PlatformSetting


def _operator_tenant_ids() -> set[int]:
    staff = User.objects.filter(Q(is_staff=True) | Q(is_superuser=True))
    return set(staff.exclude(tenant=None).values_list("tenant_id", flat=True))


def window_end(tenant, row: PlatformSetting | None = None) -> datetime | None:
    """Last moment this account may use the free plan (None = no limit for it)."""
    row = row or PlatformSetting.load()
    if not row.free_days or not row.free_since:
        return None
    if tenant.created_at >= row.free_since:
        start = tenant.created_at
    elif row.free_existing_since:
        start = row.free_existing_since
    else:
        return None
    if tenant.pk in _operator_tenant_ids():
        return None
    return start + timedelta(days=row.free_days)


def is_over(tenant, now: datetime | None = None, row: PlatformSetting | None = None) -> bool:
    """True when this tenant is on the free plan and its free time is up."""
    if tenant.subscription_tier != Tenant.Tier.BASIC:
        return False
    end = window_end(tenant, row)
    return end is not None and (now or timezone.now()) >= end


def state(tenant, now: datetime | None = None) -> dict | None:
    """For the UI: None when the free plan has no end for this tenant (or it is on a paid one)."""
    if tenant.subscription_tier != Tenant.Tier.BASIC:
        return None
    end = window_end(tenant)
    if end is None:
        return None
    now = now or timezone.now()
    return {
        "ends_at": end.isoformat(),
        "ended": now >= end,
        "days_left": max(0, math.ceil((end - now).total_seconds() / 86400)),
    }


def paused_count(row: PlatformSetting, now: datetime | None = None) -> int:
    """How many active accounts would have their AI paused right now under ``row``."""
    now = now or timezone.now()
    tenants = Tenant.objects.filter(is_active=True, subscription_tier=Tenant.Tier.BASIC)
    return sum(1 for tenant in tenants if is_over(tenant, now, row))
