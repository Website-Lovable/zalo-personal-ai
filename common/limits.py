"""Plan prices, limits and price-page lines: the ONE place every reader goes through (price page,
checkout, commission via the order amount, and the limit checks).

A value is resolved in three layers:
1. the defaults below (prices: BILLING_PRICE_*_VND);
2. what the operator changed in Quản trị › Bảng giá (apps.billing.PlanConfig);
3. per tenant: entitlements kept from before such a change while a paid period runs
   (tenant.settings["billing"]["locked"]), then tenant.settings["limits"].
"""

from __future__ import annotations

from datetime import datetime, timedelta

# max_ai_turns_month: trần "lượt AI" mỗi tháng lịch (apps/billing/usage.py). Đề xuất
# 28/12/2026 chưa được anh Sơn chốt số — xem căn cứ chi phí trong apps/billing/usage.py.
# None = không giới hạn. tenant.settings["limits"]["max_ai_turns_month"] ghi đè được từng
# tenant (Operator Console), giống mọi khoá khác trong TIER_LIMITS.
TIER_LIMITS: dict[str, dict] = {
    "basic": {
        "max_channels": 2,
        "max_users": 5,
        "max_contacts": 500,
        "ai_enabled": True,
        "max_ai_turns_month": 200,
        "max_groups": 1,
    },
    "pro": {
        "max_channels": 10,
        "max_users": 20,
        "max_contacts": 5000,
        "ai_enabled": True,
        "max_ai_turns_month": 1500,
        "max_groups": 5,
    },
    "enterprise": {
        "max_channels": 100,
        "max_users": 200,
        "max_contacts": 50000,
        "ai_enabled": True,
        "max_ai_turns_month": 6000,
        "max_groups": None,
    },
}

# Features that need a minimum plan (the rest are in every plan). tenant.settings["features"]
# can switch one on/off for a tenant (e.g. a trial). The UI shows a locked feature as disabled with
# the hint from FEATURE_INFO; the API refuses it with 403 "plan_required".
TIER_ORDER = ("basic", "pro", "enterprise")
FEATURE_MIN_TIER: dict[str, str] = {"analytics_export": "pro"}
FEATURE_INFO: dict[str, str] = {"analytics_export": "Xuất báo cáo CSV"}

# How a limit is named in a message a customer reads.
RESOURCE_DISPLAY = {"channels": "kênh Zalo", "users": "người dùng", "contacts": "liên hệ"}

TIER_DISPLAY = {
    "basic": "Base",
    "pro": "Pro",
    "enterprise": "Enterprise",
}


# Public price list shown on the pricing / signup pages. The tier code "basic" is shown as
# "Base". VND prices come from settings (BILLING_PRICE_*_VND) and are what OnePay charges
# (apps/billing); price_usd is kept for reference only.
PLAN_CATALOG: list[dict] = [
    {
        "code": "basic",
        "name": "Base",
        "price_usd": 0,
        "price_label": "Miễn phí",
        "tagline": "Dùng thử trợ lý AI cho cá nhân, cửa hàng nhỏ.",
        "features": [
            "AI soạn và tự trả lời tin nhắn Zalo theo quy chế của bạn",
            "Duyệt tin trước khi gửi, dừng AI bất cứ lúc nào",
            "Hỗ trợ qua email",
        ],
    },
    {
        "code": "pro",
        "name": "Pro",
        "price_usd": 20,
        "tagline": "Cho doanh nghiệp nhỏ có đội bán hàng.",
        "features": [
            "Mọi tính năng của Base",
            "Hỗ trợ ưu tiên",
        ],
    },
    {
        "code": "enterprise",
        "name": "Enterprise",
        "price_usd": 50,
        "tagline": "Cho doanh nghiệp nhiều chi nhánh, nhiều đội.",
        "features": [
            "Mọi tính năng của Pro",
            "Hỗ trợ riêng khi triển khai",
        ],
    },
]
PAID_TIERS = ("pro", "enterprise")

# What the operator may change per tier. A stored None on a limit means "không giới hạn".
LIMIT_KEYS = (
    "max_channels",
    "max_users",
    "max_contacts",
    "max_ai_turns_month",
    "max_groups",
)


def default_plan_values(tier: str) -> dict:
    """The tier as shipped, before any change made in the operator console."""
    from django.conf import settings

    plan = next(p for p in PLAN_CATALOG if p["code"] == tier)
    return {
        "price_vnd": int(settings.BILLING_PRICES_VND.get(tier, 0)),
        "period_prices": {},  # {"6": total for 6 months}; a missing period = months x monthly
        **{key: TIER_LIMITS[tier][key] for key in LIMIT_KEYS},
        "tagline": plan["tagline"],
        "features": list(plan["features"]),
    }


def plan_overrides() -> dict[str, dict]:
    from apps.billing.models import PlanConfig

    return dict(PlanConfig.objects.values_list("tier", "values"))


def plan_values(tier: str, overrides: dict | None = None) -> dict:
    """Defaults + operator changes. Unknown tiers are read as Base."""
    tier = tier if tier in TIER_LIMITS else "basic"
    overrides = plan_overrides() if overrides is None else overrides
    return {**default_plan_values(tier), **overrides.get(tier, {})}


def price_vnd(tier: str) -> int:
    """Monthly price in VND of a tier (0 for the free Base tier)."""
    if tier not in PAID_TIERS:
        return 0
    return int(plan_values(tier)["price_vnd"])


def price_for(tier: str, months: int, values: dict | None = None) -> int:
    """Total in VND for ``months`` of a tier: the period price if set, else months x monthly."""
    if tier not in PAID_TIERS:
        return 0
    values = values or plan_values(tier)
    special = (values.get("period_prices") or {}).get(str(months))
    return int(special) if special else int(values["price_vnd"]) * months


def format_vnd(amount: int) -> str:
    return f"{int(amount):,}".replace(",", ".") + "đ"


def price_label(amount: int, free_days: int | None = None) -> str:
    if amount:
        return f"{format_vnd(amount)}/tháng"
    return f"Miễn phí {free_days} ngày" if free_days else "Miễn phí"


def plan_catalog() -> list[dict]:
    """Every tier as the price page shows it (copy, safe to serialize)."""
    from django.conf import settings

    from apps.billing.platform import free_days

    overrides = plan_overrides()
    days = free_days()
    catalog = []
    for plan in PLAN_CATALOG:
        code = plan["code"]
        values = plan_values(code, overrides)
        price = int(values["price_vnd"]) if code in PAID_TIERS else 0
        catalog.append(
            {
                **plan,
                "tagline": values["tagline"],
                "features": list(values["features"]),
                "price_vnd": price,
                "price_label": price_label(price, days if code == "basic" else None),
                # Total per period that can be bought, e.g. {"1": 499000, "12": 4990000}.
                "month_prices": {
                    str(m): price_for(code, m, values) for m in settings.BILLING_MONTH_OPTIONS
                }
                if code in PAID_TIERS
                else {},
                "free_days": days if code == "basic" else None,
                "limits": {key: values[key] for key in LIMIT_KEYS}
                | {"ai_enabled": TIER_LIMITS[code]["ai_enabled"]},
                # Extra rows of the comparison table on "Gói và thanh toán" (None = unlimited).
                "compare": {
                    "max_groups": values["max_groups"],
                    "analytics_export": TIER_ORDER.index(code)
                    >= TIER_ORDER.index(FEATURE_MIN_TIER["analytics_export"]),
                },
            }
        )
    return catalog


def tier_limits(tier: str) -> dict:
    """The limits a tier gives today (no per-tenant layer)."""
    tier = tier if tier in TIER_LIMITS else "basic"
    values = plan_values(tier)
    return {**TIER_LIMITS[tier], **{key: values[key] for key in LIMIT_KEYS}}


def active_lock(tenant, now: datetime | None = None) -> dict | None:
    """Price and limits this tenant keeps from before the operator changed its plan.

    Written by apps.billing.plans.update_plan for customers inside a paid (or gifted) period;
    it holds until that period ends (plus the grace days while it is not renewed). A tier set
    by hand without an end date keeps it for as long as it stays that way."""
    from django.conf import settings
    from django.utils import timezone

    billing = (tenant.settings or {}).get("billing") or {}
    lock = billing.get("locked")
    if not lock or lock.get("tier") != tenant.subscription_tier:
        return None
    until = lock.get("until")
    if not until:
        return None if billing.get("auto_expire") else lock
    end = datetime.fromisoformat(until)
    if billing.get("paid_until") == until:
        end += timedelta(days=settings.BILLING_GRACE_DAYS)
    return lock if (now or timezone.now()) < end else None


def _more_generous(a, b):
    return None if a is None or b is None else max(a, b)


def get_limits(tenant) -> dict:
    limits = tier_limits(tenant.subscription_tier)
    lock = active_lock(tenant)
    if lock:
        # Never less than what was bought; an improvement applies at once.
        for key, kept in lock["limits"].items():
            limits[key] = _more_generous(limits.get(key), kept)
    overrides = (tenant.settings or {}).get("limits", {})
    return {**limits, **overrides}


def check_limit(tenant, resource: str, current_count: int) -> tuple[bool, str]:
    """Return (ok, error_message). ok=False means the limit is already reached."""
    limit = get_limits(tenant).get(f"max_{resource}")
    if limit is None:
        return True, ""
    if current_count >= limit:
        tier = TIER_DISPLAY.get(tenant.subscription_tier, tenant.subscription_tier)
        name = RESOURCE_DISPLAY.get(resource, resource)
        msg = f"Gói {tier} chỉ cho phép tối đa {limit} {name}. Hãy nâng cấp gói để thêm."
        return False, msg
    return True, ""


def has_feature(tenant, feature: str) -> bool:
    override = ((tenant.settings or {}).get("features") or {}).get(feature)
    if override is not None:
        return bool(override)
    need = FEATURE_MIN_TIER.get(feature)
    if need is None:
        return True
    tier = tenant.subscription_tier if tenant.subscription_tier in TIER_ORDER else "basic"
    return TIER_ORDER.index(tier) >= TIER_ORDER.index(need)


def feature_state(tenant) -> dict[str, dict]:
    """What the UI needs to lock a feature: allowed flag, plan to upgrade to, and a reason a
    customer can act on — which feature, which plan opens it, which plan they are on now."""
    tier = tenant.subscription_tier if tenant.subscription_tier in TIER_ORDER else "basic"
    tier_name = TIER_DISPLAY[tier]
    out = {}
    for key, need in FEATURE_MIN_TIER.items():
        need_name = TIER_DISPLAY[need]
        name = FEATURE_INFO.get(key, key)
        out[key] = {
            "allowed": has_feature(tenant, key),
            "min_tier": need,
            "min_tier_name": need_name,
            "tier": tier,
            "tier_name": tier_name,
            "name": name,
            # Said in full so a locked button can explain itself without a tooltip
            # (a phone has no hover): what is locked, what opens it, where you are now.
            "hint": f"{name} có ở gói {need_name} trở lên. Gói hiện tại của bạn là {tier_name}.",
        }
    return out
