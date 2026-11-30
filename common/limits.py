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
    "basic": "Basic",
    "pro": "Pro",
    "enterprise": "Enterprise",
}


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
