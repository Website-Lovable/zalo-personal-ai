"""Who is behind a channel: nick name, masked phone number and role (admin vs assistant)."""

from __future__ import annotations

import re

ROLE_ADMIN = "admin"
ROLE_ASSISTANT = "assistant"
ROLE_LABELS = {
    ROLE_ADMIN: "Nick quản trị",
    ROLE_ASSISTANT: "Nick trợ lý (khách)",
}


def normalize_phone(raw: str) -> str:
    """Digits only; ``+84`` / ``84`` prefix becomes a leading 0. Returns "" if not a phone."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("84") and len(digits) in (11, 12):
        digits = "0" + digits[2:]
    return digits if 9 <= len(digits) <= 11 else ""


def mask_phone(raw: str) -> str:
    """``0983581369`` -> ``0983 *** 369``. The full number is never sent to the browser."""
    phone = normalize_phone(raw)
    if not phone:
        return ""
    return f"{phone[:4]} *** {phone[-3:]}"


def channel_identity(channel) -> dict:
    config = channel.config or {}
    is_personal = channel.channel_type == "zalo_personal"
    role = ""
    if is_personal:
        role = ROLE_ASSISTANT if config.get("speak_as") == "consultant" else ROLE_ADMIN
    return {
        "nick_name": str(config.get("zalo_display_name") or channel.name or ""),
        "phone_masked": mask_phone(str(config.get("account_phone") or "")) if is_personal else "",
        "role": role,
        "role_label": ROLE_LABELS.get(role, ""),
    }
