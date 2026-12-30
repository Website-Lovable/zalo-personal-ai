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


def connected(channel) -> bool:
    """A personal channel that really is logged in to Zalo right now."""
    return bool(
        channel.status == "active"
        and channel.is_active
        and channel.connected_at
        and (channel.config or {}).get("zalo_account_id")
    )


def running_elsewhere(channel, siblings):
    """The sibling channel (same tenant) that is logged in with this channel's Zalo account.

    One Zalo account runs on one channel only: scanning its QR code on a second channel makes
    Zalo kick the first. ``None`` when this channel is connected itself or nothing matches.
    Channels released before the account id was remembered are matched by the nick name.
    """
    if channel.channel_type != "zalo_personal" or connected(channel):
        return None
    config = channel.config or {}
    account = config.get("zalo_account_id") or config.get("released_account_id")
    name = config.get("zalo_display_name")
    for other in siblings:
        theirs = other.config or {}
        if other.pk == channel.pk or other.channel_type != channel.channel_type:
            continue
        if not connected(other):
            continue
        if account:
            if theirs.get("zalo_account_id") == account:
                return other
        elif name and theirs.get("zalo_display_name") == name:
            return other
    return None
