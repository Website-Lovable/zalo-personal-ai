"""Per-tenant AI skills (V6.0 GĐ2): switch, monthly cap and usage of each paid skill.

Three layers decide whether a skill may run for a tenant, the strictest wins:

1. the machine's .env flags and keys (the safety ceiling, same for every tenant);
2. the operator's cap / block for this tenant (staff, Operator Console);
3. the tenant's own switch and monthly cap (Cài đặt > Trợ lý AI > Kỹ năng AI).

Usage is counted per calendar month (local time) in ``AISkillUsage``; the cost shown to the
owner is that count times an estimated unit cost (VND), not a provider invoice.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from .models import AISkill, AISkillSetting, AISkillUsage

logger = logging.getLogger(__name__)

VISION = AISkill.VISION
VOICE = AISkill.VOICE
VIDEO = AISkill.VIDEO
WEB_SEARCH = AISkill.WEB_SEARCH
DESIGN = AISkill.DESIGN
MUSIC = AISkill.MUSIC
CRS_LEADS = AISkill.CRS_LEADS


@dataclass(frozen=True)
class SkillInfo:
    key: str
    description: str
    unit: str
    # Rough cost of one use in VND (provider list prices, 1 USD ≈ 26,000 đ).
    unit_cost_vnd: int


CATALOGUE: tuple[SkillInfo, ...] = (
    SkillInfo(VISION, "AI nhìn ảnh khách gửi và đọc chữ trong ảnh.", "ảnh", 120),
    SkillInfo(VOICE, "AI nghe tin nhắn thoại và chuyển thành chữ để trả lời.", "tin thoại", 50),
    SkillInfo(VIDEO, "AI xem hình và nghe tiếng trong video khách gửi.", "video", 800),
    SkillInfo(WEB_SEARCH, "AI tự tra thông tin công khai trên mạng khi khách hỏi.", "lần tra", 500),
    SkillInfo(DESIGN, "AI vẽ thiệp, poster thơ, ảnh minh họa gửi kèm tin.", "ảnh", 30),
    SkillInfo(MUSIC, "AI sáng tác và thu âm bài hát (bản mp3) gửi khách.", "bài", 5000),
    SkillInfo(
        CRS_LEADS,
        "Khách để lại số điện thoại thì gửi sang phần mềm quản lý khách và báo bạn qua Zalo.",
        "khách",
        0,
    ),
)
BY_KEY = {s.key: s for s in CATALOGUE}


def _tenant_id(tenant) -> int:
    return getattr(tenant, "pk", tenant)


def month_start(now=None):
    return timezone.localdate(now or timezone.now()).replace(day=1)


def system_status(skill: str) -> tuple[bool, str]:
    """(available on this machine, why not). The .env ceiling, identical for every tenant."""
    if skill == VISION:
        return bool(
            settings.AI_VISION_ENABLED
        ), "Tính năng xem ảnh chưa mở trên hệ thống. Liên hệ hỗ trợ để bật."
    if skill == VOICE:
        from . import speech

        if not settings.STT_ENABLED or settings.STT_BACKEND == "off":
            return False, "Tính năng nghe tin thoại chưa mở trên hệ thống. Liên hệ hỗ trợ để bật."
        return (
            speech.enabled(),
            "Tính năng nghe tin thoại chưa mở trên hệ thống. Liên hệ hỗ trợ để bật.",
        )
    if skill == VIDEO:
        return bool(
            settings.AI_VIDEO_ENABLED
        ), "Tính năng xem video chưa mở trên hệ thống. Liên hệ hỗ trợ để bật."
    if skill == WEB_SEARCH:
        return (
            bool(settings.AI_WEB_SEARCH_ENABLED),
            "Tính năng tra cứu trên mạng chưa mở trên hệ thống. Liên hệ hỗ trợ để bật.",
        )
    if skill == DESIGN:
        return bool(
            settings.AI_IMAGE_ENABLED
        ), "Tính năng thiết kế ảnh chưa mở trên hệ thống. Liên hệ hỗ trợ để bật."
    if skill == MUSIC:
        if not settings.AI_MUSIC_ENABLED:
            return False, "Tính năng thu âm bài hát chưa mở trên hệ thống. Liên hệ hỗ trợ để bật."
        from apps.music.generator import get_music_service

        return (
            get_music_service() is not None,
            "Tính năng thu âm bài hát chưa mở trên hệ thống. Liên hệ hỗ trợ để bật.",
        )
    if skill == CRS_LEADS:
        return (
            bool(settings.CRS_INTEGRATION_ENABLED),
            "Kết nối phần mềm quản lý khách chưa mở trên hệ thống. Liên hệ hỗ trợ để bật.",
        )
    return False, "Kỹ năng không tồn tại."


def setting_for(tenant, skill: str) -> AISkillSetting:
    """The stored choice, or an unsaved default (on, no cap)."""
    found = AISkillSetting.objects.filter(tenant_id=_tenant_id(tenant), skill=skill).first()
    return found or AISkillSetting(tenant_id=_tenant_id(tenant), skill=skill)


def effective_limit(setting: AISkillSetting) -> int | None:
    caps = [c for c in (setting.monthly_limit, setting.operator_cap) if c is not None]
    return min(caps) if caps else None


def used(tenant, skill: str, now=None) -> int:
    row = AISkillUsage.objects.filter(
        tenant_id=_tenant_id(tenant), skill=skill, month=month_start(now)
    ).first()
    return row.count if row else 0


def switched_on(tenant, skill: str) -> bool:
    """On at every layer, ignoring this month's usage (for the cached prompt part)."""
    if not system_status(skill)[0]:
        return False
    setting = setting_for(tenant, skill)
    return setting.enabled and not setting.operator_disabled


def remaining(tenant, skill: str, now=None) -> int | None:
    """Uses left this month: None = no monthly cap, 0 = none (off, blocked or used up)."""
    if not system_status(skill)[0]:
        return 0
    setting = setting_for(tenant, skill)
    if not setting.enabled or setting.operator_disabled:
        return 0
    limit = effective_limit(setting)
    if limit is None:
        return None
    return max(0, limit - used(tenant, skill, now))


def allowed(tenant, skill: str, now=None) -> bool:
    left = remaining(tenant, skill, now)
    return left is None or left > 0


def record_use(tenant, skill: str, n: int = 1, now=None) -> None:
    """Count ``n`` uses this month. Never raises: counting must not break a reply."""
    if n <= 0:
        return
    key = {"tenant_id": _tenant_id(tenant), "skill": skill, "month": month_start(now)}
    try:
        with transaction.atomic():
            if not AISkillUsage.objects.filter(**key).update(count=F("count") + n):
                try:
                    with transaction.atomic():
                        AISkillUsage.objects.create(**key, count=n)
                except IntegrityError:  # created by a parallel worker in between
                    AISkillUsage.objects.filter(**key).update(count=F("count") + n)
    except Exception:  # noqa: BLE001
        logger.exception("skills: could not count %s for tenant %s", skill, key["tenant_id"])


def overview(tenant, now=None) -> list[dict]:
    """Every skill with its state, caps, usage and estimated cost this month."""
    stored = {s.skill: s for s in AISkillSetting.objects.filter(tenant_id=_tenant_id(tenant))}
    counts = dict(
        AISkillUsage.objects.filter(
            tenant_id=_tenant_id(tenant), month=month_start(now)
        ).values_list("skill", "count")
    )
    rows = []
    for info in CATALOGUE:
        setting = stored.get(info.key) or AISkillSetting(skill=info.key)
        available, why = system_status(info.key)
        count = counts.get(info.key, 0)
        limit = effective_limit(setting)
        if not available:
            state, note = "system_off", why
        elif setting.operator_disabled:
            state, note = "blocked", "Nhà cung cấp đã khóa kỹ năng này cho tài khoản của bạn."
        elif not setting.enabled:
            state, note = "off", ""
        elif limit is not None and count >= limit:
            state, note = "limit_reached", "Đã dùng hết hạn mức tháng này."
        else:
            state, note = "on", ""
        rows.append(
            {
                "skill": info.key,
                "name": AISkill(info.key).label,
                "description": info.description,
                "unit": info.unit,
                "unit_cost_vnd": info.unit_cost_vnd,
                "enabled": setting.enabled,
                "monthly_limit": setting.monthly_limit,
                "operator_cap": setting.operator_cap,
                "operator_disabled": setting.operator_disabled,
                "effective_limit": limit,
                "system_available": available,
                "state": state,
                "note": note,
                "used_this_month": count,
                "cost_this_month_vnd": count * info.unit_cost_vnd,
            }
        )
    return rows


def update(tenant, skill: str, **values) -> AISkillSetting:
    setting, _ = AISkillSetting.objects.get_or_create(tenant_id=_tenant_id(tenant), skill=skill)
    for name, value in values.items():
        setattr(setting, name, value)
    if values:
        setting.save(update_fields=[*values, "updated_at"])
    return setting
