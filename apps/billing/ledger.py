"""Writing the revenue ledger (RevenueEntry)."""

from __future__ import annotations

from .models import RevenueEntry


def record_payment(order, *, amount_vnd=None, method=None, actor=None, note="") -> RevenueEntry:
    """One line for a paid order. ``amount_vnd`` is what really arrived, when it differs."""
    last = (
        RevenueEntry.objects.filter(tenant_id=order.tenant_id, amount_vnd__gt=0)
        .order_by("-created_at", "-id")
        .first()
    )
    if last is None:
        kind = RevenueEntry.Kind.NEW
    elif last.tier == order.tier:
        kind = RevenueEntry.Kind.RENEW
    else:
        kind = RevenueEntry.Kind.CHANGE
    return RevenueEntry.objects.create(
        tenant=order.tenant,
        tenant_name=order.tenant.name,
        data_origin=order.data_origin,
        kind=kind,
        method=method or order.provider,
        tier=order.tier,
        months=order.months,
        amount_vnd=order.amount_vnd if amount_vnd is None else amount_vnd,
        order=order,
        actor=actor,
        note=note[:500],
        sandbox=order.sandbox,
        period_start=order.period_start,
        period_end=order.period_end,
    )
