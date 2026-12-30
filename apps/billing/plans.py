"""Operator changes to price, limits and price-page lines of a plan."""

from __future__ import annotations

from django.db import transaction

from apps.accounts.models import Tenant
from common.audit import log_action
from common.limits import (
    LIMIT_KEYS,
    PAID_TIERS,
    active_lock,
    default_plan_values,
    plan_values,
    tier_limits,
)

from .models import PlanConfig


def update_plan(tier: str, changes: dict, *, actor=None, request=None) -> dict:
    """Apply ``changes`` to a tier and return its new values.

    Customers inside a paid or gifted period keep the price and entitlements they had until
    that period ends (common.limits.active_lock). Free accounts follow the new values at once.
    """
    with transaction.atomic():
        row, _ = PlanConfig.objects.select_for_update().get_or_create(tier=tier)
        before = plan_values(tier, {tier: row.values})
        after = {**before, **changes}
        kept = 0
        entitlements = ("price_vnd", "period_prices", *LIMIT_KEYS)
        if tier in PAID_TIERS and any(before[key] != after[key] for key in entitlements):
            kept = _keep_old_terms(tier, before["price_vnd"])
        defaults = default_plan_values(tier)
        row.values = {key: value for key, value in after.items() if value != defaults[key]}
        row.save()
        diff = {k: [before[k], after[k]] for k in after if before[k] != after[k]}
        log_action(
            "operator.plan_changed",
            user=actor,
            changes={"tier": tier, "changed": diff, "kept_old_terms": kept},
            request=request,
        )
    return after


def _keep_old_terms(tier: str, old_price: int) -> int:
    """Freeze the current terms on every customer inside a period (call BEFORE saving)."""
    limits = tier_limits(tier)
    old_limits = {key: limits[key] for key in LIMIT_KEYS}
    kept = 0
    for tenant in Tenant.objects.select_for_update().filter(subscription_tier=tier):
        billing = dict((tenant.settings or {}).get("billing") or {})
        if billing.get("trial") or active_lock(tenant):
            continue  # nobody paid for a trial; an older promise is not overwritten
        billing["locked"] = {
            "tier": tier,
            "price_vnd": old_price,
            "limits": old_limits,
            "until": billing.get("paid_until") if billing.get("auto_expire") else None,
        }
        tenant.settings = {**(tenant.settings or {}), "billing": billing}
        tenant.save(update_fields=["settings", "updated_at"])
        kept += 1
    return kept
