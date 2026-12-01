"""Per-tenant plan limits. Defaults come from TIER_LIMITS; tenant.settings["limits"] overrides."""

from __future__ import annotations

TIER_LIMITS: dict[str, dict] = {
    "basic": {"max_channels": 2, "max_users": 5, "max_contacts": 500, "ai_enabled": True},  # noqa: E501
    "pro": {"max_channels": 10, "max_users": 20, "max_contacts": 5000, "ai_enabled": True},  # noqa: E501
    "enterprise": {
        "max_channels": 100,
        "max_users": 200,
        "max_contacts": 50000,
        "ai_enabled": True,
    },  # noqa: E501
}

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
    return [
        {
            **plan,
            "price_vnd": price_vnd(plan["code"]),
            "price_label": price_label(plan["code"]),
            "limits": dict(TIER_LIMITS[plan["code"]]),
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
        msg = f"Gói {tier} chỉ cho phép tối đa {limit} {resource}. Hãy nâng cấp gói để thêm."
        return False, msg
    return True, ""
