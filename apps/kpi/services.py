"""KPI numbers (bộ não V4.4 mục 11-12). Read-only aggregates; never message content.

Rules from the spec that this module keeps:
- KPI only measures. It never stops the app, never touches the kill switch, and never changes
  how the AI replies (no other app imports this module).
- Counted only while "Theo dõi KPI" was on; old data is never back-filled.
- Each KPI gets exactly one label: met / not_met / insufficient. "insufficient" whenever group
  A or group B has fewer than MIN_SAMPLE conversations, or the number cannot be measured yet.
- Thresholds are provisional ("tạm") until the owner approves them.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta

from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.conversations.models import Conversation, Message
from apps.permissions.models import ApprovalQueue
from common.audit import log_action

from .models import KPISetting

MIN_SAMPLE = 50  # conversations per group before any verdict (spec 11.3, 12.5)
TREND_WEEKS = 4
GROUPS = ("A", "B")

# Order, names and provisional thresholds from the table in spec 11.2.
# kind: how the group-A value is compared with the threshold.
#   ratio_of_b -> A >= threshold * B        gte -> A >= threshold        lte -> A <= threshold
KPIS = [
    {
        "key": "reply_rate",
        "name": "Tỷ lệ khách trả lời",
        "group": "value",
        "measure": "Khách trả lời lại ≥ 1 lần / khách đã được trả lời",
        "kind": "ratio_of_b",
        "default": 0.95,
        "unit": "percent",
        "threshold_text": "≥ {pct} mức nhóm người làm",
    },
    {
        "key": "qualified_lead_rate",
        "name": "Tỷ lệ ra lead đủ điều kiện",
        "group": "value",
        "measure": "Hội thoại thành lead nóng / tổng hội thoại",
        "kind": "ratio_of_b",
        "default": 1.0,
        "unit": "percent",
        "threshold_text": "≥ {pct} mức nhóm người làm",
    },
    {
        "key": "owner_time_saved",
        "name": "Giờ chủ tiết kiệm",
        "group": "value",
        "measure": "Ước tính theo số thao tác của người (gửi tay, duyệt) mỗi hội thoại, A so với B",
        "kind": "gte",
        "default": 0.5,
        "unit": "percent",
        "threshold_text": "Giảm ≥ {pct}",
    },
    {
        "key": "csat",
        "name": "Hài lòng khách (CSAT)",
        "group": "guard",
        "measure": "Khảo sát 1 câu, thang 1-5",
        "kind": "gte",
        "default": 4.0,
        "unit": "score",
        "threshold_text": "≥ {num}",
    },
    {
        "key": "incident_rate",
        "name": "Tỷ lệ sự cố nghiêm trọng",
        "group": "guard",
        "measure": "Hội thoại có lỗi nặng / tổng hội thoại",
        "kind": "lte",
        "default": 0.02,
        "unit": "percent",
        "threshold_text": "≤ {pct} (S1 = 0)",
    },
    {
        "key": "draft_edit_rate",
        "name": "Tỷ lệ chủ sửa dự thảo",
        "group": "guard",
        "measure": "Dự thảo chủ sửa / tổng dự thảo AI đã duyệt",
        "kind": "lte",
        "default": 0.30,
        "unit": "percent",
        "threshold_text": "≤ {pct} (từ tuần 3)",
    },
]
KPI_KEYS = [k["key"] for k in KPIS]

# Numbers with no data source yet. Shown as "Chưa đủ dữ liệu" with this note.
NO_SOURCE = {
    "csat": "Chưa bật khảo sát CSAT nên chưa có điểm.",
    "incident_rate": "Chưa có sổ ghi sự cố S1/S2 nên chưa tính được.",
}


# --- settings ---------------------------------------------------------------------------
def get_setting(tenant) -> KPISetting:
    setting, _ = KPISetting.objects.get_or_create(tenant=tenant)
    return setting


def effective_thresholds(setting: KPISetting) -> dict[str, float]:
    return {k["key"]: float(setting.thresholds.get(k["key"], k["default"])) for k in KPIS}


def set_enabled(setting: KPISetting, enabled: bool, *, user=None, request=None) -> KPISetting:
    if bool(enabled) == setting.enabled:
        return setting
    now = timezone.now().isoformat()
    periods = list(setting.periods or [])
    if enabled:
        periods.append({"start": now, "end": None})
    elif periods and periods[-1].get("end") is None:
        periods[-1] = {**periods[-1], "end": now}
    setting.enabled = bool(enabled)
    setting.periods = periods
    setting.save(update_fields=["enabled", "periods", "updated_at"])
    log_action(
        "kpi.enabled" if enabled else "kpi.disabled",
        tenant=setting.tenant,
        user=user,
        obj=setting,
        request=request,
    )
    return setting


def set_thresholds(setting: KPISetting, values: dict, *, user=None, request=None) -> dict:
    """Change thresholds; every change is audit-logged with old and new value (spec 12.6)."""
    current = effective_thresholds(setting)
    changes = {}
    new = dict(setting.thresholds or {})
    for key, raw in values.items():
        if key not in KPI_KEYS:
            raise ValueError(f"KPI không hợp lệ: {key}")
        try:
            value = float(raw)
        except (TypeError, ValueError):
            raise ValueError(f"Ngưỡng không hợp lệ: {key}") from None
        upper = 5.0 if key == "csat" else 10.0
        if not 0 <= value <= upper:
            raise ValueError(f"Ngưỡng ngoài khoảng cho phép: {key}")
        if value != current[key]:
            changes[key] = {"from": current[key], "to": value}
            new[key] = value
    if changes:
        setting.thresholds = new
        setting.save(update_fields=["thresholds", "updated_at"])
        log_action(
            "kpi.threshold_changed",
            tenant=setting.tenant,
            user=user,
            obj=setting,
            changes=changes,
            request=request,
        )
    return changes


def set_thresholds_approved(setting: KPISetting, approved: bool, *, user=None, request=None):
    if bool(approved) == setting.thresholds_approved:
        return
    setting.thresholds_approved = bool(approved)
    setting.save(update_fields=["thresholds_approved", "updated_at"])
    log_action(
        "kpi.thresholds_approved" if approved else "kpi.thresholds_provisional",
        tenant=setting.tenant,
        user=user,
        obj=setting,
        changes={"thresholds": effective_thresholds(setting)},
        request=request,
    )


def set_channel_groups(setting: KPISetting, groups: dict, *, user=None, request=None):
    from apps.channels.models import Channel

    valid = set(Channel.objects.for_tenant(setting.tenant).values_list("id", flat=True))
    clean = {}
    for cid, group in (groups or {}).items():
        try:
            cid_int = int(cid)
        except (TypeError, ValueError):
            raise ValueError("Kênh không hợp lệ.") from None
        if cid_int not in valid:
            raise ValueError("Kênh không thuộc tài khoản này.")
        if group not in GROUPS:
            raise ValueError("Nhóm chỉ được là A hoặc B.")
        clean[str(cid_int)] = group
    if clean != (setting.channel_groups or {}):
        old = setting.channel_groups
        setting.channel_groups = clean
        setting.save(update_fields=["channel_groups", "updated_at"])
        log_action(
            "kpi.groups_changed",
            tenant=setting.tenant,
            user=user,
            obj=setting,
            changes={"from": old, "to": clean},
            request=request,
        )


# --- weeks and windows ------------------------------------------------------------------
def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _aware(day: date) -> datetime:
    return timezone.make_aware(datetime.combine(day, datetime.min.time()))


def _windows(setting: KPISetting, start: datetime, end: datetime) -> list[tuple]:
    """Parts of [start, end) during which tracking was on."""
    out = []
    for p in setting.periods or []:
        ps = parse_datetime(p.get("start") or "")
        pe = parse_datetime(p["end"]) if p.get("end") else None
        if ps is None:
            continue
        lo, hi = max(ps, start), min(pe or end, end)
        if lo < hi:
            out.append((lo, hi))
    return out


def _in_windows(field: str, windows) -> Q:
    q = Q(pk__in=[])
    for lo, hi in windows:
        q |= Q(**{f"{field}__gte": lo, f"{field}__lt": hi})
    return q


# --- computation ------------------------------------------------------------------------
def _group_of(setting: KPISetting):
    groups = setting.channel_groups or {}
    return lambda channel_id: groups.get(str(channel_id), "A")


def _raw_counts(setting: KPISetting, windows) -> dict:
    """Per-group counts for the given windows. Reads ids/timestamps only, never content."""
    tenant = setting.tenant
    group_of = _group_of(setting)
    counts = {g: defaultdict(int) for g in GROUPS}
    if not windows:
        return counts

    msgs = (
        Message.objects.for_tenant(tenant)
        .filter(_in_windows("created_at", windows))
        .order_by("created_at")
        .values_list("conversation_id", "conversation__channel_id", "direction", "is_ai_generated")
    )
    conv_group: dict[int, str] = {}
    has_inbound: set[int] = set()
    reached: set[int] = set()  # got at least one reply from us
    replied: set[int] = set()  # customer wrote again after our first reply
    for conv_id, channel_id, direction, is_ai in msgs:
        g = conv_group.setdefault(conv_id, group_of(channel_id))
        if direction == Message.Direction.INBOUND:
            has_inbound.add(conv_id)
            if conv_id in reached:
                replied.add(conv_id)
        else:
            reached.add(conv_id)
            if not is_ai:
                counts[g]["manual_sends"] += 1

    for conv_id in has_inbound:
        g = conv_group[conv_id]
        counts[g]["conversations"] += 1
        if conv_id in reached:
            counts[g]["reached"] += 1
        if conv_id in replied:
            counts[g]["replied"] += 1

    hot = (
        Conversation.objects.for_tenant(tenant)
        .filter(is_hot_lead=True, pk__in=has_inbound)
        .filter(_in_windows("hot_lead_at", windows))
        .values_list("pk", flat=True)
    )
    for conv_id in hot:
        counts[conv_group[conv_id]]["hot_leads"] += 1

    reviewed = (
        ApprovalQueue.objects.for_tenant(tenant)
        .filter(kind=ApprovalQueue.Kind.DRAFT, conversation__isnull=False)
        .filter(status__in=["approved", "modified", "rejected"])
        .filter(_in_windows("reviewed_at", windows))
        .values_list("conversation__channel_id", "status")
    )
    for channel_id, status in reviewed:
        g = group_of(channel_id)
        counts[g]["drafts_reviewed"] += 1
        if status == "modified":
            counts[g]["drafts_modified"] += 1
    return counts


def _ratio(num, den):
    return (num / den) if den else None


def _values(c: dict) -> dict:
    """KPI values for one group from its raw counts. None = cannot be measured."""
    conversations = c["conversations"]
    actions = c["manual_sends"] + c["drafts_reviewed"]
    return {
        "reply_rate": _ratio(c["replied"], c["reached"]),
        "qualified_lead_rate": _ratio(c["hot_leads"], conversations),
        "owner_actions_per_conversation": _ratio(actions, conversations),
        "csat": None,
        "incident_rate": None,
        "draft_edit_rate": _ratio(c["drafts_modified"], c["drafts_reviewed"]),
    }


def _evaluate(kpi: dict, a, b, threshold: float, enough: bool):
    """Return (value_a, status). status is met / not_met / insufficient."""
    key = kpi["key"]
    if key == "owner_time_saved":
        pa, pb = a["owner_actions_per_conversation"], b["owner_actions_per_conversation"]
        value = (1 - pa / pb) if (pa is not None and pb) else None
    else:
        value = a[key]
    if not enough or value is None:
        return value, "insufficient"
    kind = kpi["kind"]
    if kind == "ratio_of_b":
        ref = b[key]
        if ref is None:
            return value, "insufficient"
        ok = value >= threshold * ref
    elif kind == "gte":
        ok = value >= threshold
    else:
        ok = value <= threshold
    return value, "met" if ok else "not_met"


def compute_week(setting: KPISetting, start_day: date) -> dict:
    """KPI table for the week starting on ``start_day`` (Monday, local time)."""
    start = _aware(start_day)
    end = start + timedelta(days=7)
    week_counts = _raw_counts(setting, _windows(setting, start, end))
    # Sample size is cumulative from the first time tracking was switched on.
    epoch = _aware(date(2000, 1, 1))
    total_counts = _raw_counts(setting, _windows(setting, epoch, end))
    sample = {
        g: {
            "week": week_counts[g]["conversations"],
            "total": total_counts[g]["conversations"],
        }
        for g in GROUPS
    }
    enough = all(sample[g]["total"] >= MIN_SAMPLE for g in GROUPS)
    vals = {g: _values(week_counts[g]) for g in GROUPS}
    thresholds = effective_thresholds(setting)
    rows = []
    for kpi in KPIS:
        key = kpi["key"]
        value, status = _evaluate(kpi, vals["A"], vals["B"], thresholds[key], enough)
        if key == "owner_time_saved":
            value_b = None
            extra = {
                "actions_per_conversation_a": vals["A"]["owner_actions_per_conversation"],
                "actions_per_conversation_b": vals["B"]["owner_actions_per_conversation"],
            }
        else:
            value_b = vals["B"][key]
            extra = {}
        rows.append(
            {
                "key": key,
                "name": kpi["name"],
                "group": kpi["group"],
                "measure": kpi["measure"],
                "unit": kpi["unit"],
                "value_a": value,
                "value_b": value_b,
                "threshold": thresholds[key],
                "threshold_kind": kpi["kind"],
                "threshold_text": _threshold_text(kpi, thresholds[key]),
                "status": status,
                "note": NO_SOURCE.get(key, ""),
                **extra,
            }
        )
    return {
        "week_start": start_day.isoformat(),
        "week_end": (start_day + timedelta(days=6)).isoformat(),
        "sample": sample,
        "min_sample": MIN_SAMPLE,
        "enough_sample": enough,
        "kpis": rows,
    }


def _threshold_text(kpi: dict, value: float) -> str:
    pct = f"{round(value * 100):g}%"
    num = f"{value:g}".replace(".", ",")
    return kpi["threshold_text"].format(pct=pct, num=num)


def tracked_weeks(setting: KPISetting, today: date | None = None) -> list[str]:
    """Mondays from the first tracking week up to this week, newest first."""
    today = today or timezone.localdate()
    starts = [parse_datetime(p["start"]) for p in setting.periods or [] if p.get("start")]
    starts = [s for s in starts if s]
    if not starts:
        return [week_start(today).isoformat()]
    first = week_start(timezone.localtime(min(starts)).date())
    out, cur = [], week_start(today)
    while cur >= first and len(out) < 104:
        out.append(cur.isoformat())
        cur -= timedelta(days=7)
    return out


def dashboard(setting: KPISetting, start_day: date | None = None) -> dict:
    """Everything the "KPI và hiệu quả" page shows. Numbers are hidden while tracking is off."""
    from apps.channels.models import Channel

    group_of = _group_of(setting)
    channels = [
        {"id": c.id, "name": c.name, "group": group_of(c.id)}
        for c in Channel.objects.for_tenant(setting.tenant).alive().order_by("id")
    ]
    base = {
        "enabled": setting.enabled,
        "thresholds_approved": setting.thresholds_approved,
        "thresholds": effective_thresholds(setting),
        "kpi_defs": [
            {"key": k["key"], "name": k["name"], "unit": k["unit"], "default": k["default"]}
            for k in KPIS
        ],
        "channels": channels,
        "min_sample": MIN_SAMPLE,
        "tracking_since": (setting.periods[0]["start"] if setting.periods else None),
    }
    if not setting.enabled:
        return base
    this_week = week_start(timezone.localdate())
    start_day = week_start(start_day) if start_day else this_week
    if start_day > this_week:
        start_day = this_week
    week = compute_week(setting, start_day)
    trend = []
    for i in range(TREND_WEEKS - 1, -1, -1):
        day = start_day - timedelta(days=7 * i)
        w = week if i == 0 else compute_week(setting, day)
        trend.append(
            {
                "week_start": w["week_start"],
                "values": {r["key"]: r["value_a"] for r in w["kpis"]},
                "status": {r["key"]: r["status"] for r in w["kpis"]},
            }
        )
    return {**base, **week, "weeks": tracked_weeks(setting), "trend": trend}
