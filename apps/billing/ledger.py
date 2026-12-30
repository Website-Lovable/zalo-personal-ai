"""Writing the revenue ledger (RevenueEntry). Commissions follow the ledger, so every way of
paying (and of refunding) is covered in one place."""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.affiliate import services as affiliate
from common.audit import log_action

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
    entry = RevenueEntry.objects.create(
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
    affiliate.on_payment(entry)
    return entry


class RefundError(Exception):
    """Shown to the operator as is (Vietnamese)."""


def refund(entry_id: int, *, reason: str, actor, request=None) -> None:
    """The money went back: take it out of the totals and cancel the unpaid commission.
    The plan itself is not touched (change it with "Đổi gói" when needed)."""
    with transaction.atomic():
        entry = RevenueEntry.objects.select_for_update().filter(pk=entry_id).first()
        if entry is None or entry.kind == RevenueEntry.Kind.GIFT:
            raise RefundError("Không tìm thấy khoản thu.")
        if entry.refunded_at:
            raise RefundError("Khoản này đã được ghi hoàn tiền rồi.")
        entry.refunded_at = timezone.now()
        entry.refund_reason = reason[:500]
        entry.save(update_fields=["refunded_at", "refund_reason", "updated_at"])
        affiliate.on_refund(entry)
        log_action(
            "billing.payment_refunded",
            tenant=entry.tenant,
            user=actor,
            obj=entry,
            changes={"amount_vnd": entry.amount_vnd, "reason": reason},
            request=request,
        )
