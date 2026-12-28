"""Per-tenant plan limits. Defaults come from TIER_LIMITS; tenant.settings["limits"] overrides."""

from __future__ import annotations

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
    },  # noqa: E501
    "pro": {
        "max_channels": 10,
        "max_users": 20,
        "max_contacts": 5000,
        "ai_enabled": True,
        "max_ai_turns_month": 1500,
    },  # noqa: E501
    "enterprise": {
        "max_channels": 100,
        "max_users": 200,
        "max_contacts": 50000,
        "ai_enabled": True,
        "max_ai_turns_month": 6000,
    },  # noqa: E501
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


def price_vnd(tier: str) -> int:
    """Monthly price in VND of a tier (0 for the free Base tier)."""
    from django.conf import settings

    return int(settings.BILLING_PRICES_VND.get(tier, 0))


def format_vnd(amount: int) -> str:
    return f"{int(amount):,}".replace(",", ".") + "đ"


def price_label(tier: str) -> str:
    amount = price_vnd(tier)
    return f"{format_vnd(amount)}/tháng" if amount else "Miễn phí"


def plan_catalog() -> list[dict]:
    """PLAN_CATALOG with each tier's VND price and limits attached (copy, safe to serialize)."""
    from apps.groups.services import PLAN_MAX_ACTIVE_GROUPS

    return [
        {
            **plan,
            "price_vnd": price_vnd(plan["code"]),
            "price_label": price_label(plan["code"]),
            "limits": dict(TIER_LIMITS[plan["code"]]),
            # Extra rows of the comparison table on "Gói và thanh toán" (None = unlimited).
            "compare": {
                "max_groups": PLAN_MAX_ACTIVE_GROUPS.get(plan["code"]),
                "analytics_export": TIER_ORDER.index(plan["code"])
                >= TIER_ORDER.index(FEATURE_MIN_TIER["analytics_export"]),
            },
        }
        for plan in PLAN_CATALOG
    ]


def get_limits(tenant) -> dict:
    defaults = TIER_LIMITS.get(tenant.subscription_tier, TIER_LIMITS["basic"]).copy()
    overrides = (tenant.settings or {}).get("limits", {})
    return {**defaults, **overrides}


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
