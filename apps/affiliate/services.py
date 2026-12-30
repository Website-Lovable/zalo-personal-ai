"""Rules of the referral program. Numbers come from settings.AFFILIATE_*; whether it runs at
all is the operator's switch (billing.PlatformSetting.affiliate_enabled).

Switching the program off stops new clicks and new referrals; people already referred under
it keep earning for their window.
"""

from __future__ import annotations

import calendar
import secrets
from datetime import date, datetime, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.billing import platform
from apps.billing.trial_claims import normalize_email, normalize_phone
from common.models import DataOrigin

from .models import Commission, Referral, ReferralClick, ReferralCode

# No 0/O, 1/I/L: the code gets read out over the phone.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
CODE_LENGTH = 7


def normalize_code(value) -> str:
    code = str(value or "").strip().upper()
    return code if len(code) == CODE_LENGTH and set(code) <= set(ALPHABET) else ""


def code_for(user) -> str:
    existing = ReferralCode.objects.filter(user=user).first()
    if existing:
        return existing.code
    for _ in range(10):
        code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
        try:
            with transaction.atomic():
                return ReferralCode.objects.create(user=user, code=code).code
        except IntegrityError:
            mine = ReferralCode.objects.filter(user=user).first()
            if mine:  # created by a parallel request
                return mine.code
    raise RuntimeError("could not allocate a referral code")


def record_click(code, ip: str | None) -> None:
    code = normalize_code(code)
    if not (code and platform.affiliate_enabled()):
        return
    if ReferralCode.objects.filter(code=code).exists():
        digest = salted_hmac("zalo-ai.ref-click", ip or "", algorithm="sha256").hexdigest()
        ReferralClick.objects.create(code=code, ip_hash=digest if ip else "")


def _can_earn(user) -> bool:
    return bool(user and user.is_active and (user.tenant is None or user.tenant.is_active))


def attribute_signup(tenant, new_owner, code) -> Referral | None:
    """Remember who referred a brand new tenant. Never yourself."""
    code = normalize_code(code)
    if not (code and platform.affiliate_enabled()):
        return None
    row = ReferralCode.objects.filter(code=code).select_related("user__tenant").first()
    if row is None or not _can_earn(row.user) or row.user.tenant_id == tenant.pk:
        return None
    email, phone = normalize_email(new_owner.email), normalize_phone(new_owner.phone)
    same_email = email and email == normalize_email(row.user.email)
    same_phone = phone and phone == normalize_phone(row.user.phone)
    if same_email or same_phone:
        return None
    return Referral.objects.create(tenant=tenant, referrer=row.user, code=code)


def add_months(value: datetime, months: int) -> datetime:
    month = value.month - 1 + months
    year, month = value.year + month // 12, month % 12 + 1
    return value.replace(
        year=year, month=month, day=min(value.day, calendar.monthrange(year, month)[1])
    )


def payout_date(paid_at: datetime, due_at: datetime) -> date:
    """AFFILIATE_PAYOUT_DAY of the month after the payment; a month later if the refund window
    is still open on that day."""
    month = add_months(timezone.localtime(paid_at).replace(day=1), 1)
    while True:
        day = date(month.year, month.month, settings.AFFILIATE_PAYOUT_DAY)
        if day >= timezone.localtime(due_at).date():
            return day
        month = add_months(month, 1)


def commission_base(amount_vnd: int) -> int:
    """Money received, VAT taken out."""
    return amount_vnd * 100 // (100 + settings.BILLING_VAT_PERCENT)


def on_payment(entry) -> Commission | None:
    """Called for every paid ledger line (inside the settlement transaction)."""
    if entry.sandbox or entry.data_origin != DataOrigin.REAL or not entry.tenant_id:
        return None
    referral = (
        Referral.objects.filter(tenant_id=entry.tenant_id)
        .select_related("referrer__tenant")
        .first()
    )
    if referral is None or not _can_earn(referral.referrer):
        return None
    now = timezone.now()
    if now >= add_months(referral.created_at, settings.AFFILIATE_WINDOW_MONTHS):
        return None
    base = commission_base(entry.amount_vnd)
    amount = base * settings.AFFILIATE_RATE_PERCENT // 100
    if amount <= 0:
        return None
    due_at = now + timedelta(days=settings.AFFILIATE_HOLD_DAYS)
    user = referral.referrer
    return Commission.objects.create(
        referrer=user,
        referrer_name=user.get_full_name() or user.username,
        tenant_id=entry.tenant_id,
        tenant_name=entry.tenant_name,
        revenue=entry,
        base_vnd=base,
        rate_percent=settings.AFFILIATE_RATE_PERCENT,
        amount_vnd=amount,
        due_at=due_at,
        payout_on=payout_date(now, due_at),
    )


def on_refund(entry) -> None:
    """A refunded payment cancels its unpaid commission; a paid one is left to the operator."""
    now = timezone.now()
    Commission.objects.filter(revenue=entry, paid_at__isnull=True, voided_at__isnull=True).update(
        voided_at=now, void_reason="Giao dịch gốc đã hoàn tiền", updated_at=now
    )


def status_of(commission: Commission, today: date | None = None) -> str:
    """void | paid | due (payout date reached) | waiting"""
    if commission.voided_at:
        return "void"
    if commission.paid_at:
        return "paid"
    return "due" if commission.payout_on <= (today or timezone.localdate()) else "waiting"
