"""Checkout, payment settlement and paid-period bookkeeping.

Plan period state lives in tenant.settings["billing"]:
    plan          tier bought online
    paid_until    ISO datetime the paid period ends
    auto_expire   True while the tier comes from an online payment (falls back to Base
                  BILLING_GRACE_DAYS after paid_until). A tier the operator sets by hand is
                  never touched, because expiry only acts when subscription_tier == plan.
    last_order    order_code of the last paid order
    sandbox       the last payment came from the OnePay test gateway
    reminded_for  paid_until value the renewal reminder was already sent for
    trial, trial_started_at   the running period is a free trial (see trial.py)
    gift          True while the running plan was given free by the operator (see grants.py)
"""

from __future__ import annotations

import logging
import secrets
import string
from datetime import datetime, timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Tenant, User
from common.audit import log_action
from common.limits import (
    PAID_TIERS,
    TIER_DISPLAY,
    active_lock,
    format_vnd,
    price_for,
    price_vnd,
)
from common.models import DataOrigin

from . import free_period, grants, ledger, onepay
from . import sepay as sepay_gateway
from .models import PaymentOrder, PlanGrant, RevenueEntry

logger = logging.getLogger(__name__)

TIER_RANK = {"basic": 0, "pro": 1, "enterprise": 2}

# How long an unpaid SePay order is offered again instead of a new one being minted.
SEPAY_ORDER_REUSE_HOURS = 24


class CheckoutError(Exception):
    """Shown to the buyer as is (Vietnamese)."""


# --- Small helpers -----------------------------------------------------------------------


def billing_info(tenant) -> dict:
    return dict((tenant.settings or {}).get("billing") or {})


def _parse(value) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def paid_until(tenant) -> datetime | None:
    return _parse(billing_info(tenant).get("paid_until"))


def online_payment_available(tenant) -> tuple[bool, str]:
    """(available, reason) for this tenant's checkout."""
    if not settings.BILLING_ENABLED:
        return False, "Thanh toán trực tuyến chưa được bật."
    try:
        cfg = onepay.OnePayConfig.from_settings()
    except onepay.OnePayConfigError:
        logger.error("OnePay is enabled but misconfigured")
        return False, "Cổng thanh toán đang bảo trì. Vui lòng thử lại sau."
    if cfg.sandbox and tenant.slug not in settings.BILLING_SANDBOX_TENANTS:
        return False, "Thanh toán trực tuyến đang chạy thử, sắp mở cho mọi khách hàng."
    return True, ""


# --- One rule for "may this tenant buy this plan" ---------------------------------------
# The server and every button in the UI (billing status -> "offers") read the same answer.

BUY, RENEW, LOWER, NO_EXPIRY = "buy", "renew", "lower", "no_expiry"


def buy_state(tenant, tier: str, now=None) -> str:
    """BUY, RENEW, LOWER (a smaller plan than the running one) or NO_EXPIRY (the running plan
    was set by the operator without an end date: there is nothing to renew)."""
    current = tenant.subscription_tier
    if current == Tenant.Tier.BASIC:
        return BUY
    info = billing_info(tenant)
    until = _parse(info.get("paid_until"))
    rank, mine = TIER_RANK.get(tier, 0), TIER_RANK.get(current, 0)
    if info.get("trial"):
        return BUY  # a trial never blocks buying any plan
    if not info.get("auto_expire"):
        if info.get("gift"):  # open-ended gift: the same plan may be bought, and becomes paid
            return BUY if rank >= mine else LOWER
        return BUY if rank > mine else NO_EXPIRY if rank == mine else LOWER
    if until is None or until <= (now or timezone.now()):
        return BUY
    return BUY if rank > mine else RENEW if rank == mine else LOWER


def carried_days(tenant, tier: str, now=None) -> int:
    """Extra days of ``tier`` for what is left of another plan, by the ratio of list prices.

    Same plan: 0, the new months are simply added after the running ones. A gift is not money,
    so nothing is carried. Trial days are free, so they are never worth more than 1:1."""
    now = now or timezone.now()
    info = billing_info(tenant)
    old = tenant.subscription_tier
    until = _parse(info.get("paid_until"))
    if old == tier or info.get("gift") or info.get("plan") != old:
        return 0
    if not (info.get("auto_expire") and until and until > now):
        return 0
    lock = active_lock(tenant, now)
    # What is left of the running plan is worth what was paid for it, not today's price.
    old_price, new_price = lock["price_vnd"] if lock else price_vnd(old), price_vnd(tier)
    if old_price <= 0 or new_price <= 0:
        return 0
    ratio = old_price / new_price
    if info.get("trial"):
        ratio = min(1.0, ratio)
    return int((until - now).total_seconds() * ratio // 86400)


def offers(tenant) -> dict:
    now = timezone.now()
    return {
        tier: {
            "state": buy_state(tenant, tier, now),
            "carried_days": carried_days(tenant, tier, now),
        }
        for tier in PAID_TIERS
    }


def _new_order_code() -> str:
    alphabet = string.ascii_uppercase + string.digits
    stamp = timezone.localtime().strftime("%y%m%d%H%M")
    return f"ZA{stamp}{''.join(secrets.choice(alphabet) for _ in range(6))}"


def public_url(path: str, request=None) -> str:
    base = (settings.PUBLIC_BASE_URL or "").rstrip("/")
    if base:
        return f"{base}{path}"
    return request.build_absolute_uri(path) if request is not None else path


# --- Checkout ----------------------------------------------------------------------------


def _validate_order(tenant, tier: str, months: int) -> int:
    """Shared tier/months/downgrade checks for any payment provider. Returns the amount."""
    if tier not in PAID_TIERS:
        raise CheckoutError("Gói không hợp lệ.")
    if months not in settings.BILLING_MONTH_OPTIONS:
        raise CheckoutError("Số tháng không hợp lệ.")
    current = tenant.subscription_tier
    state = buy_state(tenant, tier)
    if state == NO_EXPIRY:
        raise CheckoutError(
            f"Gói {TIER_DISPLAY[tier]} của bạn đang dùng không có ngày hết hạn, chưa cần mua thêm."
        )
    if state == LOWER:
        raise CheckoutError(
            f"Bạn đang dùng gói {TIER_DISPLAY.get(current, current)}, cao hơn gói "
            f"{TIER_DISPLAY[tier]}. Vui lòng liên hệ chúng tôi nếu muốn đổi gói."
        )
    amount = price_for(tier, months)
    if amount <= 0:
        raise CheckoutError("Gói này chưa có giá.")
    return amount


def sepay_available(tenant=None) -> tuple[bool, str]:
    """(available, reason) for SePay bank-transfer checkout. The answer is the same for every
    tenant today, so the public price list calls it with no tenant at all."""
    if not settings.SEPAY_ENABLED:
        return False, "Chuyển khoản qua SePay chưa được bật."
    try:
        sepay_gateway.SePayConfig.from_settings()
    except sepay_gateway.SePayConfigError:
        logger.error("SePay is enabled but misconfigured")
        return False, "Chuyển khoản đang bảo trì. Vui lòng thử lại sau."
    return True, ""


def create_sepay_checkout(
    *, tenant, user, tier: str, months: int, client_ip: str | None, request=None
):
    """Create a pending order and return (order, bank-transfer instructions dict)."""
    ok, reason = sepay_available(tenant)
    if not ok:
        raise CheckoutError(reason)
    amount = _validate_order(tenant, tier, months)
    cfg = sepay_gateway.SePayConfig.from_settings()
    # Opening the same checkout again must show the same QR, not mint another order: the buyer
    # may already have the first code in their banking app, and a pile of pending orders makes
    # the payment history unreadable (bug found 29/12 testing SePay end to end).
    order = (
        PaymentOrder.objects.for_tenant(tenant)
        .filter(
            provider=PaymentOrder.Provider.SEPAY,
            status=PaymentOrder.Status.PENDING,
            tier=tier,
            months=months,
            amount_vnd=amount,
            created_at__gte=timezone.now() - timedelta(hours=SEPAY_ORDER_REUSE_HOURS),
        )
        .order_by("-created_at")
        .first()
    )
    reused = order is not None
    if order is None:
        order = PaymentOrder.objects.create(
            tenant=tenant,
            data_origin=DataOrigin.REAL,  # every SePay transfer is real money, no sandbox mode
            order_code=_new_order_code(),
            provider=PaymentOrder.Provider.SEPAY,
            sandbox=False,
            tier=tier,
            months=months,
            amount_vnd=amount,
            created_by=user,
            client_ip=client_ip,
        )
    bank_transfer = {
        "bank_name": cfg.bank_name,
        "account_number": cfg.bank_account,
        "account_holder": cfg.bank_holder,
        "amount_vnd": amount,
        "content": order.order_code,
        "qr_url": sepay_gateway.qr_url(cfg, amount_vnd=amount, content=order.order_code),
    }
    log_action(
        "billing.checkout_created",
        tenant=tenant,
        user=user,
        obj=order,
        changes={
            "tier": tier,
            "months": months,
            "amount_vnd": amount,
            "provider": "sepay",
            "reused_pending_order": reused,
        },
        request=request,
    )
    return order, bank_transfer


def create_checkout(*, tenant, user, tier: str, months: int, client_ip: str | None, request=None):
    """Create a pending order and return (order, OnePay redirect URL)."""
    ok, reason = online_payment_available(tenant)
    if not ok:
        raise CheckoutError(reason)
    amount = _validate_order(tenant, tier, months)
    cfg = onepay.OnePayConfig.from_settings()
    order = PaymentOrder.objects.create(
        tenant=tenant,
        data_origin=DataOrigin.DEMO if cfg.sandbox else DataOrigin.REAL,
        order_code=_new_order_code(),
        sandbox=cfg.sandbox,
        tier=tier,
        months=months,
        amount_vnd=amount,
        created_by=user,
        client_ip=client_ip,
    )
    url = onepay.build_payment_url(
        cfg,
        order_code=order.order_code,
        order_info=f"{order.order_code} {tier.upper()}",
        amount_vnd=amount,
        return_url=public_url("/api/billing/onepay/return/", request),
        again_url=public_url("/app/#/pricing", request),
        client_ip=client_ip or "",
    )
    log_action(
        "billing.checkout_created",
        tenant=tenant,
        user=user,
        obj=order,
        changes={"tier": tier, "months": months, "amount_vnd": amount, "sandbox": cfg.sandbox},
        request=request,
    )
    return order, url


# --- Settlement (return URL + IPN) -------------------------------------------------------


def settle(params: dict, via: str) -> tuple[bool, PaymentOrder | None]:
    """Apply a signed OnePay reply. Returns (signature_ok, order). Idempotent."""
    params = {str(k): str(v) for k, v in params.items()}
    try:
        cfg = onepay.OnePayConfig.from_settings()
    except onepay.OnePayConfigError:
        logger.error("OnePay reply received but OnePay is misconfigured")
        return False, None
    if not onepay.verify(params, cfg.secure_secret):
        logger.warning("OnePay %s with bad signature for %s", via, params.get("vpc_MerchTxnRef"))
        return False, None
    code = params.get("vpc_MerchTxnRef", "")
    with transaction.atomic():
        order = (
            PaymentOrder.objects.select_for_update()
            .select_related("tenant")
            .filter(order_code=code)
            .first()
        )
        if order is None:
            logger.warning("OnePay %s for unknown order %s", via, code)
            return True, None
        if order.status == PaymentOrder.Status.PAID:
            return True, order  # already settled by the other channel
        txn_code = params.get("vpc_TxnResponseCode", "")
        problems = []
        if params.get("vpc_Merchant") and params["vpc_Merchant"] != cfg.merchant:
            problems.append("merchant_mismatch")
        if params.get("vpc_Amount") and params["vpc_Amount"] != str(order.amount_vnd * 100):
            problems.append("amount_mismatch")
        order.raw_response = {k: v for k, v in params.items() if k != "vpc_SecureHash"}
        order.response_code = txn_code[:10]
        order.provider_txn_no = params.get("vpc_TransactionNo", "")[:40]
        order.confirmed_via = via
        if txn_code == "0" and not problems:
            order.status = PaymentOrder.Status.PAID
            order.paid_at = timezone.now()
            order.response_message = onepay.response_message("0")
            _activate_plan(order)
            ledger.record_payment(order)
        else:
            order.status = PaymentOrder.Status.FAILED
            order.response_message = (
                "Dữ liệu thanh toán không khớp đơn hàng. Vui lòng liên hệ chúng tôi."
                if problems
                else onepay.response_message(txn_code)
            )[:255]
        order.save()
        paid = order.status == PaymentOrder.Status.PAID
        log_action(
            "billing.order_paid" if paid else "billing.order_failed",
            tenant=order.tenant,
            obj=order,
            changes={
                "via": via,
                "response_code": txn_code,
                "problems": problems,
                "amount_vnd": order.amount_vnd,
                "tier": order.tier,
                "sandbox": order.sandbox,
            },
        )
        if paid:
            transaction.on_commit(lambda: _notify_paid(order.pk))
        elif problems:
            transaction.on_commit(lambda: _notify_problem(order.pk, problems))
    return True, order


# --- Settlement (SePay webhook) ----------------------------------------------------------


def settle_sepay(payload: dict) -> tuple[bool, PaymentOrder | None]:
    """Apply one already-signature-verified SePay webhook payload. Returns (matched, order).

    Idempotent: a repeat delivery of the same transaction finds the order already PAID and
    does nothing further. ``amount mismatch`` is treated like OnePay's ``problems`` case: the
    order is marked FAILED and the owner/ops are told, but the plan is never activated.
    """
    sepay_txn_id = str(payload.get("id") or "")
    transfer_type = str(payload.get("transferType") or "")
    if transfer_type and transfer_type != "in":
        return False, None  # an outgoing transfer from our own account, not a payment
    try:
        amount = int(payload.get("transferAmount") or 0)
    except (TypeError, ValueError):
        amount = 0
    code = sepay_gateway.extract_order_code(
        str(payload.get("content") or ""), str(payload.get("description") or "")
    )
    if not code:
        logger.info("SePay webhook %s: no order code found in transfer memo", sepay_txn_id)
        return False, None
    with transaction.atomic():
        order = (
            PaymentOrder.objects.select_for_update()
            .select_related("tenant")
            .filter(order_code=code, provider=PaymentOrder.Provider.SEPAY)
            .first()
        )
        if order is None:
            logger.warning("SePay webhook %s for unknown order %s", sepay_txn_id, code)
            return False, None
        if order.status == PaymentOrder.Status.PAID:
            return True, order  # already settled (repeat delivery)
        order.sepay_txn_id = sepay_txn_id or None
        order.raw_response = dict(payload)
        order.confirmed_via = "sepay_wh"
        if amount and amount == order.amount_vnd:
            order.status = PaymentOrder.Status.PAID
            order.paid_at = timezone.now()
            order.response_message = "Đã nhận chuyển khoản qua SePay."
            order.provider_txn_no = sepay_txn_id[:40]
            _activate_plan(order)
            ledger.record_payment(order)
        else:
            order.status = PaymentOrder.Status.FAILED
            order.response_message = (
                f"Số tiền chuyển khoản ({amount:,}đ) không khớp đơn hàng ({order.amount_vnd:,}đ)."
            )[:255]
        order.save()
        paid = order.status == PaymentOrder.Status.PAID
        log_action(
            "billing.order_paid" if paid else "billing.order_failed",
            tenant=order.tenant,
            obj=order,
            changes={
                "via": "sepay_wh",
                "sepay_txn_id": sepay_txn_id,
                "amount_vnd": amount,
                "expected_vnd": order.amount_vnd,
                "tier": order.tier,
            },
        )
        if paid:
            transaction.on_commit(lambda: _notify_paid(order.pk))
        else:
            transaction.on_commit(lambda: _notify_problem(order.pk, ["amount_mismatch"]))
    return True, order


def _activate_plan(order: PaymentOrder) -> None:
    """Switch the tenant to the bought tier and extend its paid period (inside settle())."""
    tenant = Tenant.objects.select_for_update().get(pk=order.tenant_id)
    now = timezone.now()
    info = billing_info(tenant)
    until = _parse(info.get("paid_until"))
    same_tier_running = tenant.subscription_tier == order.tier and until is not None and until > now
    start = until if same_tier_running else now
    bonus = carried_days(tenant, order.tier, now)
    end = start + timedelta(days=settings.BILLING_PERIOD_DAYS * order.months + bonus)
    old_tier = tenant.subscription_tier
    tenant.subscription_tier = order.tier
    info.update(
        plan=order.tier,
        paid_until=end.isoformat(),
        auto_expire=True,
        trial=False,
        gift=False,
        last_order=order.order_code,
        sandbox=order.sandbox,
        reminded_for=None,
    )
    if not same_tier_running:
        info.pop("locked", None)  # a new period is bought on today's terms
    signup = dict((tenant.settings or {}).get("signup") or {})
    if signup.get("requested_tier"):
        signup["requested_tier"] = None
    tenant.settings = {**(tenant.settings or {}), "billing": info, "signup": signup}
    tenant.save(update_fields=["subscription_tier", "settings", "updated_at"])
    order.tenant = tenant
    order.period_start, order.period_end = start, end
    log_action(
        "tenant.plan_activated",
        tenant=tenant,
        obj=tenant,
        changes={
            "from": old_tier,
            "to": order.tier,
            "paid_until": end.isoformat(),
            "order": order.order_code,
            "sandbox": order.sandbox,
            "carried_days": bonus,
        },
    )
    grants.close_open(tenant, PlanGrant.EndReason.BOUGHT)


# --- Manual confirmation (operator) -----------------------------------------------------


def confirm_manually(
    order_code: str, *, actor, note: str, amount_vnd: int | None = None, request=None
) -> PaymentOrder:
    """The operator saw the money: mark the order paid and switch the plan on."""
    with transaction.atomic():
        order = (
            PaymentOrder.objects.select_for_update()
            .select_related("tenant")
            .filter(order_code=order_code)
            .first()
        )
        if order is None:
            raise CheckoutError("Không tìm thấy đơn thanh toán.")
        if order.status == PaymentOrder.Status.PAID:
            raise CheckoutError("Đơn này đã được ghi nhận thanh toán rồi.")
        order.status = PaymentOrder.Status.PAID
        order.paid_at = timezone.now()
        order.confirmed_via = "manual"
        order.response_message = "Đã xác nhận thủ công."
        _activate_plan(order)
        ledger.record_payment(
            order, amount_vnd=amount_vnd, method=RevenueEntry.Method.MANUAL, actor=actor, note=note
        )
        order.save()
        log_action(
            "billing.order_confirmed_manually",
            tenant=order.tenant,
            user=actor,
            obj=order,
            changes={
                "amount_vnd": order.amount_vnd if amount_vnd is None else amount_vnd,
                "tier": order.tier,
                "months": order.months,
                "note": note,
            },
            request=request,
        )
        transaction.on_commit(lambda: _notify_paid(order.pk))
    return order


def record_manual_payment(
    tenant, *, tier: str, months: int, amount_vnd: int, note: str, actor, request=None
) -> PaymentOrder:
    """Money received outside any checkout (bank transfer, cash, contract)."""
    if tier not in PAID_TIERS:
        raise CheckoutError("Gói không hợp lệ.")
    with transaction.atomic():
        order = PaymentOrder.objects.create(
            tenant=tenant,
            data_origin=DataOrigin.REAL,
            order_code=_new_order_code(),
            provider=PaymentOrder.Provider.MANUAL,
            sandbox=False,
            tier=tier,
            months=months,
            amount_vnd=amount_vnd,
            created_by=actor,
        )
        return confirm_manually(order.order_code, actor=actor, note=note, request=request)


# --- E-mails -----------------------------------------------------------------------------


def _owner_emails(tenant) -> list[str]:
    return list(
        User.objects.filter(tenant=tenant, role=User.Role.OWNER, is_active=True)
        .exclude(email="")
        .values_list("email", flat=True)
    )


def _send(subject, lines, recipients) -> bool:
    from apps.accounts.signup import _send as send

    return send(f"[{settings.PRODUCT_NAME}] {subject}", "\n".join(lines), recipients)


def _notify_paid(order_pk: int) -> None:
    order = PaymentOrder.objects.select_related("tenant").get(pk=order_pk)
    tenant = order.tenant
    tag = " (THỬ NGHIỆM - sandbox)" if order.sandbox else ""
    end = timezone.localtime(order.period_end).strftime("%d/%m/%Y") if order.period_end else "-"
    provider_name = dict(PaymentOrder.Provider.choices).get(order.provider, order.provider)
    lines = [
        f"Doanh nghiệp: {tenant.name}",
        f"Mã đơn hàng: {order.order_code}{tag}",
        f"Gói: {TIER_DISPLAY.get(order.tier, order.tier)} - {order.months} tháng",
        f"Số tiền: {format_vnd(order.amount_vnd)}",
        f"Mã giao dịch {provider_name}: {order.provider_txn_no or '-'}",
        f"Gói có hiệu lực đến: {end}",
    ]
    _send(
        f"Thanh toán thành công gói {TIER_DISPLAY.get(order.tier, order.tier)}",
        ["Cảm ơn bạn đã thanh toán.", "", *lines, "", settings.PRODUCT_NAME],
        _owner_emails(tenant),
    )
    _send(
        f"Đã thu tiền: {tenant.name} - {format_vnd(order.amount_vnd)}{tag}",
        [*lines, f"Tenant #{tenant.pk} ({tenant.slug})"],
        list(settings.SIGNUP_NOTIFY_EMAILS),
    )


def _notify_problem(order_pk: int, problems: list[str]) -> None:
    order = PaymentOrder.objects.select_related("tenant").get(pk=order_pk)
    _send(
        f"CẦN KIỂM TRA thanh toán {order.order_code}",
        [
            f"Doanh nghiệp: {order.tenant.name} (tenant #{order.tenant_id})",
            f"OnePay báo mã {order.response_code}, nhưng dữ liệu không khớp: {', '.join(problems)}",
            f"Đơn: {order.tier} {order.months} tháng, {format_vnd(order.amount_vnd)}",
            "Gói KHÔNG được kích hoạt. Đối soát với OnePay trước khi xử lý tay.",
        ],
        list(settings.SIGNUP_NOTIFY_EMAILS),
    )


# --- Housekeeping (Celery beat, hourly) -------------------------------------------------


def expire_stale_orders(now=None) -> int:
    now = now or timezone.now()
    cutoff = now - timedelta(minutes=settings.BILLING_ORDER_TTL_MINUTES)
    return PaymentOrder.objects.filter(
        status=PaymentOrder.Status.PENDING, created_at__lt=cutoff
    ).update(status=PaymentOrder.Status.EXPIRED, updated_at=now)


def expire_paid_plans(now=None) -> dict:
    """Remind owners before the paid period ends; fall back to Base after the grace days."""
    now = now or timezone.now()
    grace = timedelta(days=settings.BILLING_GRACE_DAYS)
    remind = timedelta(days=settings.BILLING_REMIND_DAYS)
    result = {"reminded": 0, "expired": 0}
    for tenant in Tenant.objects.exclude(subscription_tier=Tenant.Tier.BASIC):
        info = billing_info(tenant)
        until = _parse(info.get("paid_until"))
        if not (info.get("auto_expire") and until) or tenant.subscription_tier != info.get("plan"):
            continue  # tier set by the operator by hand: never touch it
        trial = bool(info.get("trial"))
        gift = bool(info.get("gift"))
        # Grace days are for customers who paid; a trial or gift ends on the day it said.
        if now >= until + (timedelta(0) if trial or gift else grace):
            with transaction.atomic():
                locked = Tenant.objects.select_for_update().get(pk=tenant.pk)
                info = billing_info(locked)
                old = locked.subscription_tier
                locked.subscription_tier = Tenant.Tier.BASIC
                info.update(auto_expire=False, trial=False, gift=False, expired_at=now.isoformat())
                locked.settings = {**(locked.settings or {}), "billing": info}
                locked.save(update_fields=["subscription_tier", "settings", "updated_at"])
                grants.close_open(locked, PlanGrant.EndReason.EXPIRED)
                log_action(
                    "tenant.trial_ended" if trial else "tenant.plan_expired",
                    tenant=locked,
                    obj=locked,
                    changes={"from": old, "to": "basic", "paid_until": until.isoformat()},
                )
            _send(
                "Đã hết thời gian dùng thử"
                if trial
                else "Gói được tặng đã hết hạn"
                if gift
                else "Gói dịch vụ đã hết hạn",
                [
                    f"Thời gian dùng thử gói {TIER_DISPLAY.get(old, old)} của {tenant.name} đã "
                    "kết thúc. Bạn không bị trừ tiền và đang ở gói Base miễn phí."
                    if trial
                    else f"Gói {TIER_DISPLAY.get(old, old)} của {tenant.name} đã hết hạn và được "
                    "chuyển về gói Base miễn phí.",
                    *(
                        [
                            "Thời gian dùng miễn phí của tài khoản cũng đã hết nên AI đang tạm "
                            "dừng tự trả lời. Bạn vẫn trả lời khách bằng tay được."
                        ]
                        if free_period.is_over(locked, now)
                        else []
                    ),
                    "Các kênh và dữ liệu vẫn được giữ. Nếu thấy cần dùng tiếp, hãy chọn gói tại "
                    "trang Cài đặt > Gói và thanh toán:",
                    public_url("/app/#/plan"),
                ],
                _owner_emails(tenant) + list(settings.SIGNUP_NOTIFY_EMAILS),
            )
            result["expired"] += 1
        elif now >= until - remind and info.get("reminded_for") != info.get("paid_until"):
            info["reminded_for"] = info.get("paid_until")
            tenant.settings = {**(tenant.settings or {}), "billing": info}
            tenant.save(update_fields=["settings", "updated_at"])
            tier_name = TIER_DISPLAY.get(tenant.subscription_tier, "")
            day = timezone.localtime(until).strftime("%d/%m/%Y")
            _send(
                "Sắp hết thời gian dùng thử"
                if trial
                else "Gói được tặng sắp hết hạn"
                if gift
                else "Gói dịch vụ sắp hết hạn",
                [
                    f"Thời gian dùng thử gói {tier_name} của {tenant.name} kết thúc ngày {day}. "
                    "Sau ngày đó tài khoản tự về gói Base miễn phí, không trừ tiền, không mất "
                    "dữ liệu."
                    if trial
                    else f"Gói {tier_name} của {tenant.name} hết hạn ngày {day}.",
                    "Muốn dùng tiếp, hãy chọn gói tại trang Cài đặt > Gói và thanh toán:"
                    if trial
                    else "Gia hạn tại trang Cài đặt > Gói và thanh toán:",
                    public_url("/app/#/plan"),
                ],
                _owner_emails(tenant),
            )
            result["reminded"] += 1
    return result


def notify_ai_turn_limit(now=None) -> int:
    """Tell the owner once per month when AI auto-replies have paused for hitting the plan's
    AI turn quota (apps/billing/usage.py); checker.skip_reason() already stops the AI itself,
    this only makes the silence visible. Dedup key mirrors ``reminded_for`` above."""
    from . import usage as ai_usage

    now = now or timezone.now()
    sent = 0
    for tenant in Tenant.objects.filter(is_active=True):
        state = ai_usage.state(tenant, now)
        if not state["over"]:
            continue
        info = billing_info(tenant)
        period_key = state["period_start"]
        if info.get("ai_limit_notified_period") == period_key:
            continue
        info["ai_limit_notified_period"] = period_key
        tenant.settings = {**(tenant.settings or {}), "billing": info}
        tenant.save(update_fields=["settings", "updated_at"])
        tier_name = TIER_DISPLAY.get(tenant.subscription_tier, tenant.subscription_tier)
        _send(
            "Đã dùng hết lượt AI tháng này",
            [
                f"Gói {tier_name} của {tenant.name} đã dùng hết {state['limit']} lượt AI "
                "trong tháng. AI tạm dừng tự trả lời tới đầu tháng sau.",
                "Bạn vẫn trả lời khách bằng tay bình thường. Muốn AI tiếp tục trả lời ngay, "
                "hãy nâng gói tại trang Cài đặt > Gói và thanh toán:",
                public_url("/app/#/plan"),
            ],
            _owner_emails(tenant),
        )
        log_action(
            "tenant.ai_turn_limit_reached",
            tenant=tenant,
            obj=tenant,
            changes={"limit": state["limit"], "used": state["used"], "period": period_key},
        )
        sent += 1
    return sent


def notify_free_period(now=None) -> int:
    """Tell owners before, and once when, the free plan's time is up (free_period.py)."""
    now = now or timezone.now()
    remind = timedelta(days=settings.BILLING_REMIND_DAYS)
    sent = 0
    for tenant in Tenant.objects.filter(is_active=True, subscription_tier=Tenant.Tier.BASIC):
        end = free_period.window_end(tenant)
        if end is None or now < end - remind:
            continue
        ended = now >= end
        key = "free_ended_notified" if ended else "free_reminded"
        info = billing_info(tenant)
        if info.get(key) == end.isoformat():
            continue
        info[key] = end.isoformat()
        tenant.settings = {**(tenant.settings or {}), "billing": info}
        tenant.save(update_fields=["settings", "updated_at"])
        day = timezone.localtime(end).strftime("%d/%m/%Y")
        _send(
            "Đã hết thời gian dùng miễn phí" if ended else "Sắp hết thời gian dùng miễn phí",
            [
                f"Thời gian dùng miễn phí của {tenant.name} đã hết ngày {day}. AI tạm dừng tự "
                "trả lời; bạn vẫn đăng nhập, trả lời khách bằng tay và giữ nguyên dữ liệu."
                if ended
                else f"Thời gian dùng miễn phí của {tenant.name} kết thúc ngày {day}. Sau đó AI "
                "tạm dừng tự trả lời; dữ liệu được giữ nguyên.",
                "Muốn AI tiếp tục trả lời, hãy chọn gói tại trang Cài đặt > Gói và thanh toán:",
                public_url("/app/#/plan"),
            ],
            _owner_emails(tenant),
        )
        if ended:
            log_action("tenant.free_period_ended", tenant=tenant, obj=tenant)
        sent += 1
    return sent
