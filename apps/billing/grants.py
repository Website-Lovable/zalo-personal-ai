"""Giving a plan away (and taking it back).

While a gift runs, tenant.settings["billing"] holds: plan = the gifted tier, paid_until = its
end (or None), auto_expire = whether it has an end, gift = True. Buying a plan turns it into a
paid one (services._activate_plan); the end date is enforced by expire_paid_plans.
"""

from __future__ import annotations

from datetime import datetime

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Tenant
from common.audit import log_action
from common.limits import PAID_TIERS, TIER_DISPLAY

from .models import PlanGrant, RevenueEntry


class GrantError(Exception):
    """Shown to the operator as is (Vietnamese)."""


def open_grant(tenant) -> PlanGrant | None:
    return PlanGrant.objects.filter(tenant=tenant, ended_at__isnull=True).first()


def close_open(tenant, reason: str) -> None:
    PlanGrant.objects.filter(tenant=tenant, ended_at__isnull=True).update(
        ended_at=timezone.now(), end_reason=reason, updated_at=timezone.now()
    )


def is_paying(tenant) -> bool:
    """On a paid plan that is neither a gift nor a trial: a gift must not overwrite it."""
    info = (tenant.settings or {}).get("billing") or {}
    if tenant.subscription_tier == Tenant.Tier.BASIC or info.get("gift"):
        return False
    return not (info.get("trial") and info.get("plan") == tenant.subscription_tier)


def _set_billing(tenant, tier: str, **changes) -> None:
    info = dict((tenant.settings or {}).get("billing") or {})
    info.update(changes)
    signup = dict((tenant.settings or {}).get("signup") or {})
    if signup.get("requested_tier"):
        signup["requested_tier"] = None
    tenant.subscription_tier = tier
    tenant.settings = {**(tenant.settings or {}), "billing": info, "signup": signup}
    tenant.save(update_fields=["subscription_tier", "settings", "updated_at"])


def grant(
    tenant_id: int, *, tier: str, ends_at: datetime | None, reason: str, actor, request=None
) -> PlanGrant:
    """Give ``tier`` until ``ends_at`` (None = no end). Giving the running gift again moves
    its end date (an extension); a different tier replaces it."""
    reason = reason.strip()[:500]
    if tier not in PAID_TIERS:
        raise GrantError("Gói không hợp lệ.")
    if not reason:
        raise GrantError("Cần ghi lý do tặng gói.")
    now = timezone.now()
    if ends_at is not None and ends_at <= now:
        raise GrantError("Ngày hết hạn phải ở tương lai.")
    with transaction.atomic():
        tenant = Tenant.objects.select_for_update().get(pk=tenant_id)
        if is_paying(tenant):
            raise GrantError(
                f"“{tenant.name}” đang dùng gói trả phí {TIER_DISPLAY[tenant.subscription_tier]}. "
                "Tặng đè sẽ làm mất phần khách đã trả; nếu cần thay, hãy dùng “Đổi gói”."
            )
        current = open_grant(tenant)
        if current is not None and current.tier == tier:
            current.ends_at, current.reason = ends_at, reason
            current.extensions += 1
            current.save(update_fields=["ends_at", "reason", "extensions", "updated_at"])
            given = current
        else:
            close_open(tenant, PlanGrant.EndReason.REPLACED)
            given = PlanGrant.objects.create(
                tenant=tenant,
                tenant_name=tenant.name,
                tier=tier,
                ends_at=ends_at,
                reason=reason,
                granted_by=actor,
            )
        _set_billing(
            tenant,
            tier,
            plan=tier,
            paid_until=ends_at.isoformat() if ends_at else None,
            auto_expire=ends_at is not None,
            gift=True,
            trial=False,
            reminded_for=None,
        )
        RevenueEntry.objects.create(
            tenant=tenant,
            tenant_name=tenant.name,
            kind=RevenueEntry.Kind.GIFT,
            method=RevenueEntry.Method.GIFT,
            tier=tier,
            actor=actor,
            note=reason,
            period_start=now,
            period_end=ends_at,
        )
        log_action(
            "tenant.plan_granted",
            tenant=tenant,
            user=actor,
            obj=tenant,
            changes={
                "tier": tier,
                "ends_at": ends_at.isoformat() if ends_at else None,
                "reason": reason,
                "extension": given.extensions,
            },
            request=request,
        )
    return given


def revoke(tenant_id: int, *, actor, request=None) -> None:
    """Take the gift back: Base at once, no grace."""
    with transaction.atomic():
        tenant = Tenant.objects.select_for_update().get(pk=tenant_id)
        current = open_grant(tenant)
        if current is None:
            raise GrantError("Khách này không có gói tặng đang chạy.")
        close_open(tenant, PlanGrant.EndReason.REVOKED)
        _set_billing(tenant, Tenant.Tier.BASIC, auto_expire=False, gift=False, paid_until=None)
        log_action(
            "tenant.grant_revoked",
            tenant=tenant,
            user=actor,
            obj=tenant,
            changes={"tier": current.tier},
            request=request,
        )
