"""Operator-editable platform settings, with the .env values as defaults."""

from .models import PlatformSetting


def trial_days() -> int:
    return PlatformSetting.load().effective_trial_days


def affiliate_enabled() -> bool:
    return PlatformSetting.load().affiliate_enabled
