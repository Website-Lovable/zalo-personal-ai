"""Lead capture, de-duplication by phone, push to CRS and owner notification.

Plain code only: the need summary comes from the normal reply call (``prompt.LEAD_SCHEMA``),
the phone number is read here from the contact's own messages (the model never sees it).
"""

from __future__ import annotations

import logging
import re
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from apps.conversations.models import Conversation, Message
from common.audit import log_action
from common.models import DataOrigin

from .adapters import CRSError, get_adapter, is_pilot
from .models import CRSLead, CRSSettings

logger = logging.getLogger(__name__)

TRANSCRIPT_MESSAGES = 30
LEAD_TEXT_FIELDS = (
    "full_name",
    "company",
    "role",
    "need_group",
    "field",
    "scale",
    "problem",
    "department",
    "headcount",
    "timeline",
)
#: Zalobot pilot: what the contact wants next (prompt.LEAD_SCHEMA "next_step").
NEXT_STEPS = ("booking", "human", "quote", "declined")
#: next_step -> handoff reason in the CRS; "booking" opens a "confirm the time" task instead.
HANDOFF_REASONS = {"human": "wants_human", "quote": "needs_quote"}
MAX_ATTEMPTS = 3
# A Vietnamese phone number as people type it: 0912 345 678, 0912.345.678, +84 912345678.
_PHONE = re.compile(r"(?<![\d])(?:\+?84|0)[\s.\-]?(?:\d[\s.\-]?){8,9}\d?(?![\d])")


def enabled() -> bool:
    return bool(getattr(settings, "CRS_INTEGRATION_ENABLED", False))


def normalize_phone(raw: str) -> str:
    """'+84 912.345.678' -> '0912345678'; '' when it is not a Vietnamese phone number."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("84"):
        digits = "0" + digits[2:]
    return digits if re.fullmatch(r"0[1-9]\d{8,9}", digits) else ""


def find_phone(texts: list[str]) -> str:
    """The latest valid phone number in these texts (oldest first), or ''."""
    for text in reversed(texts):
        for match in reversed(_PHONE.findall(text or "")):
            phone = normalize_phone(match)
            if phone:
                return phone
    return ""


def transcript(conversation: Conversation, limit: int = TRANSCRIPT_MESSAGES) -> str:
    """The latest messages as plain text, oldest first: '[06/12 19:30] Khách: ...'."""
    messages = list(
        Message.objects.for_tenant(conversation.tenant)
        .filter(conversation=conversation)
        .order_by("-id")[:limit]
    )
    name = conversation.contact.display_name or "Khách"
    lines = []
    for m in reversed(messages):
        when = timezone.localtime(m.zalo_timestamp or m.created_at).strftime("%d/%m %H:%M")
        who = name if m.direction == Message.Direction.INBOUND else "Mình"
        body = (m.content or "").strip() or f"[{m.get_message_type_display()}]"
        lines.append(f"[{when}] {who}: {body}")
    return "\n".join(lines)


def _settings_for(tenant) -> CRSSettings | None:
    return CRSSettings.objects.for_tenant(tenant).filter(enabled=True).first()


def push_on(tenant, config: CRSSettings | None, *, counting: bool = True) -> bool:
    """Leads of this tenant go to a CRS (and the owner's Zalo notice). ``counting=False``
    ignores this month's usage (for the cached part of the prompt)."""
    from apps.ai_engine import skills

    if config is None or not config.enabled or not enabled():
        return False
    check = skills.allowed if counting else skills.switched_on
    return check(tenant.pk, skills.CRS_LEADS)


def email_recipients(config: CRSSettings) -> list[str]:
    """Where lead e-mails go: the addresses the owner typed, else every active owner."""
    from apps.accounts.models import User

    typed = [a.strip() for a in (config.email_recipients or "").split(",") if a.strip()]
    if typed:
        return typed
    return list(
        User.objects.filter(tenant_id=config.tenant_id, role="owner", is_active=True)
        .exclude(email="")
        .values_list("email", flat=True)
    )


def delivery_on(tenant, *, counting: bool = True) -> bool:
    """A new lead leaves the app and reaches a person: CRS push or e-mail."""
    config = CRSSettings.objects.for_tenant(tenant).first()
    if config is None:
        return False
    if push_on(tenant, config, counting=counting):
        return True
    return config.notify_email and bool(email_recipients(config))


def lead_reaches_owner(conversation: Conversation) -> bool:
    """Would a lead from this chat reach the owner (delivery on, contact typed a number)?

    The lead push / e-mail is itself the handover to a person, so a consultant channel
    can answer "Thầy Sơn sẽ gọi lại" instead of going silent (anh Sơn, 07/12/2026).
    """
    if not delivery_on(conversation.tenant):
        return False
    inbound = (
        Message.objects.for_tenant(conversation.tenant)
        .filter(conversation=conversation, direction=Message.Direction.INBOUND)
        .values_list("content", flat=True)
    )
    return bool(find_phone(list(inbound)))


def recently_captured(conversation: Conversation) -> bool:
    """A lead of this chat was passed on within the repeat window: a person has the case."""
    since = timezone.now() - timedelta(hours=settings.CRS_LEAD_REPEAT_HOURS)
    leads = (
        CRSLead.objects.for_tenant(conversation.tenant)
        .filter(conversation=conversation, created_at__gte=since)
        .exclude(status=CRSLead.Status.FAILED)
    )
    if not delivery_on(conversation.tenant):
        # Only listed in the app: nobody has been told about these yet.
        leads = leads.exclude(status=CRSLead.Status.SAVED)
    return leads.exists()


#: Default label from the first CRS setup; the channel type tells the real source.
DEFAULT_SOURCE_LABEL = "Zalo OA"


def source_label(config: CRSSettings | None, channel) -> str:
    """ "Zalo cá nhân" for a personal account, not the old blanket "Zalo OA" (anh Sơn, 07/12)."""
    label = (config.source_label or "").strip() if config is not None else ""
    if label and label != DEFAULT_SOURCE_LABEL:
        return label  # the owner set his own label
    return channel.get_channel_type_display() if channel is not None else DEFAULT_SOURCE_LABEL


def _recent(tenant, phone: str):
    since = timezone.now() - timedelta(hours=settings.CRS_LEAD_REPEAT_HOURS)
    return (
        CRSLead.objects.for_tenant(tenant)
        .filter(phone=phone, created_at__gte=since)
        .exclude(status=CRSLead.Status.FAILED)
        .order_by("-id")
        .first()
    )


def _merge_into_recent(tenant, phone: str, fields: dict, lead: dict) -> bool:
    """Same phone pushed within ``CRS_LEAD_REPEAT_HOURS``: keep new details here, send nothing.

    07/12/2026 the model re-worded the lead on every later message ("Gọi sớm...", "Họ đang
    rất cần..."), so the same lead went to the CRS (and its e-mail) and to the owner's Zalo
    three times. One push and one notice per phone per window; later messages only fill in
    the stored record.
    """
    recent = _recent(tenant, phone)
    if recent is None:
        return False
    changed = []
    for key, value in fields.items():
        if key == "next_step":
            if value and value != recent.next_step and recent.next_step != "declined":
                recent.next_step = value
                changed.append(key)
        elif key == "call_now":
            if value and not recent.call_now:
                recent.call_now = True
                changed.append(key)
        elif value and value != getattr(recent, key):
            setattr(recent, key, value)
            changed.append(key)
    summary = str(lead.get("summary") or "")[:500]
    if summary and summary != recent.summary:
        recent.summary = summary
        changed.append("summary")
    if changed:
        recent.save(update_fields=changed)
        log_action("crs.lead_merged", obj=recent, changes={"fields": changed})
        if {"next_step", "call_now"} & set(changed):
            pk = recent.pk
            transaction.on_commit(lambda: _enqueue_handoff(pk))
    return True


def capture_lead(conversation: Conversation, message: Message, lead: dict) -> CRSLead | None:
    """Record the lead the model spotted and deliver it. None when nothing to do.

    The record in the app ("Khách để lại số") never depends on a CRS being connected.
    """
    if not lead:
        return None
    inbound = (
        Message.objects.for_tenant(conversation.tenant)
        .filter(conversation=conversation, direction=Message.Direction.INBOUND)
        .order_by("id")
        .values_list("content", flat=True)
    )
    phone = find_phone(list(inbound))
    if not phone:
        return None  # no number the contact typed themselves: nothing a person can call back
    fields = {k: str(lead.get(k) or "")[:255] for k in LEAD_TEXT_FIELDS}
    fields["full_name"] = (fields["full_name"] or conversation.contact.display_name)[:255]
    fields["call_now"] = lead.get("call_now") is True
    step = str(lead.get("next_step") or "")
    fields["next_step"] = step if step in NEXT_STEPS else ""
    if _merge_into_recent(conversation.tenant, phone, fields, lead):
        return None  # already pushed + announced lately: no second CRS push, no second notice
    previous = (
        CRSLead.objects.for_tenant(conversation.tenant)
        .filter(conversation=conversation, phone=phone)
        .exclude(status=CRSLead.Status.FAILED)
        .order_by("-id")
        .first()
    )
    if previous and all(getattr(previous, k) == v for k, v in fields.items()):
        return None  # nothing new since the last push for this conversation
    return _record(conversation, message, phone, fields, str(lead.get("summary") or ""))


def _not_a_customer(conversation: Conversation) -> bool:
    """A number typed by family, a friend or a colleague is not a lead."""
    from apps.ai_engine.prompt import family_pairing
    from apps.contacts.models import Contact

    kind = Contact.RelationshipType
    if conversation.contact.relationship_type in (kind.FAMILY, kind.FRIEND, kind.COLLEAGUE):
        return True
    return bool(family_pairing(conversation))


def capture_typed_phone(message_id: int) -> CRSLead | None:
    """Safety net: a contact typed a phone number and the reply pipeline recorded nothing
    (AI off, a person took over, the model failed or did not flag it)."""
    message = (
        Message.objects.select_related("conversation__contact", "conversation__channel")
        .filter(pk=message_id, direction=Message.Direction.INBOUND)
        .first()
    )
    if message is None or _is_app_notice(message.content):
        return None
    conversation = message.conversation
    phone = find_phone([message.content])
    if not phone or _not_a_customer(conversation) or _recent(conversation.tenant, phone):
        return None
    fields = {"full_name": conversation.contact.display_name[:255]}
    return _record(conversation, message, phone, fields, "")


def _is_app_notice(content: str) -> bool:
    """Our own lead/alert notice arriving on another channel of the same owner."""
    return (content or "").lstrip().startswith(("🔔", "⚠️"))


def _record(
    conversation: Conversation, message: Message, phone: str, fields: dict, summary: str
) -> CRSLead | None:
    from apps.ai_engine import skills

    tenant = conversation.tenant
    config = CRSSettings.objects.for_tenant(tenant).first()
    push = push_on(tenant, config)
    email = config is not None and config.notify_email
    with transaction.atomic():
        record, created = CRSLead.objects.get_or_create(
            source_message=message,
            defaults={
                "tenant": tenant,
                "channel": conversation.channel,
                "conversation": conversation,
                "contact": conversation.contact,
                "phone": phone,
                **fields,
                "summary": summary[:500],
                "source": source_label(config, conversation.channel),
                "transcript": transcript(conversation),
                "captured_at": message.zalo_timestamp or message.created_at,
                "status": CRSLead.Status.PENDING if push else CRSLead.Status.SAVED,
                "data_origin": conversation.data_origin,
            },
        )
        if not created:
            return None
        if push:
            skills.record_use(tenant.pk, skills.CRS_LEADS)
        log_action(
            "crs.lead_captured",
            obj=record,
            changes={"lead_id": record.pk, "conversation_id": conversation.pk},
        )
        # Two channels at the same time (anh Sơn, 06/12): CRS and the owner's notice.
        if push:
            transaction.on_commit(lambda: _enqueue(record.pk))
        if push or email:
            transaction.on_commit(lambda: _enqueue_notify(record.pk))
        else:
            transaction.on_commit(lambda: _refresh_screen(record))
    return record


def _refresh_screen(lead: CRSLead) -> None:
    from apps.dashboard.notifications import notify

    notify(lead.tenant_id, "crs.lead", scope=lead, lead_id=lead.pk, status=lead.status)


def backfill_leads(tenant, days: int = 90, limit: int = 5000) -> int:
    """List numbers contacts typed earlier but that were never recorded. Records only:
    nothing is pushed or e-mailed for old messages."""
    since = timezone.now() - timedelta(days=days)
    messages = (
        Message.objects.for_tenant(tenant)
        .filter(
            direction=Message.Direction.INBOUND,
            created_at__gte=since,
            content__regex=r"(0|84)([ .\-]?[0-9]){8,}",
        )
        .select_related("conversation__contact", "conversation__channel")
        .order_by("-id")[:limit]
    )
    known = set(CRSLead.objects.for_tenant(tenant).values_list("phone", flat=True))
    config = CRSSettings.objects.for_tenant(tenant).first()
    added = 0
    for message in messages:  # newest first: one record per phone, from its latest message
        phone = find_phone([message.content])
        conversation = message.conversation
        if not phone or phone in known or _is_app_notice(message.content):
            continue
        if _not_a_customer(conversation):
            continue
        known.add(phone)
        _, created = CRSLead.objects.get_or_create(
            source_message=message,
            defaults={
                "tenant": conversation.tenant,
                "channel": conversation.channel,
                "conversation": conversation,
                "contact": conversation.contact,
                "phone": phone,
                "full_name": conversation.contact.display_name[:255],
                "source": source_label(config, conversation.channel),
                "transcript": transcript(conversation),
                "captured_at": message.zalo_timestamp or message.created_at,
                "status": CRSLead.Status.SAVED,
                "data_origin": conversation.data_origin,
            },
        )
        added += created
    return added


def _enqueue(lead_id: int, countdown: int = 0) -> None:
    from .tasks import push_lead_task

    push_lead_task.apply_async(args=[lead_id], countdown=countdown)


def _enqueue_handoff(lead_id: int) -> None:
    from .tasks import zalobot_handoff_task

    zalobot_handoff_task.delay(lead_id)


def _enqueue_notify(lead_id: int) -> None:
    from .tasks import notify_lead_task

    notify_lead_task.delay(lead_id)


def notify_new_lead(lead_id: int) -> str:
    lead = CRSLead.objects.select_related("tenant").filter(pk=lead_id).first()
    config = CRSSettings.objects.for_tenant(lead.tenant).first() if lead else None
    if lead is None or config is None:
        return ""
    return notify_owner(lead, config)


def push_lead(lead_id: int) -> CRSLead | None:
    """Create the lead in CRS, or add a note if the phone is already there. Then notify."""
    lead = CRSLead.objects.select_related("tenant", "channel").filter(pk=lead_id).first()
    if lead is None or lead.status == CRSLead.Status.SENT:
        return lead
    config = CRSSettings.objects.for_tenant(lead.tenant).first()
    if not enabled() or config is None or not config.enabled:
        return _hold(lead, "crs_disabled")
    demo = lead.data_origin == DataOrigin.DEMO
    if test_mode(config, lead) and not demo:
        return _hold(lead, "test_mode: chỉ gửi lead mẫu cho tới khi anh duyệt chạy thật")
    if demo and not test_mode(config, lead) and config.adapter != "mock":
        return _hold(lead, "demo_lead_in_live_crs")  # rule 6: demo never mixes with real
    adapter = get_adapter(config, lead)
    lead.attempts += 1
    try:
        existing = adapter.find_by_phone(lead.phone)
        if existing is None:
            lead.crs_lead_id = adapter.create_lead(lead)
            lead.action = CRSLead.Action.CREATED
        else:
            lead.crs_lead_id = adapter.add_note(existing, lead) or existing
            lead.action = CRSLead.Action.UPDATED
    except CRSError as exc:
        lead.last_error = str(exc)[:500]
        retry = exc.retry and lead.attempts < MAX_ATTEMPTS
        lead.status = CRSLead.Status.PENDING if retry else CRSLead.Status.FAILED
        lead.adapter = adapter.name
        lead.save()
        log_action(
            "crs.lead_push_failed",
            obj=lead,
            changes={"lead_id": lead.pk, "error": lead.last_error, "attempt": lead.attempts},
        )
        if retry:
            _enqueue(lead.pk, countdown=exc.retry_after or 60 * lead.attempts)
        else:
            notify_owner(lead, config)  # second message: "not in CRS yet, add it by hand"
        return lead
    lead.status = CRSLead.Status.SENT
    lead.adapter = adapter.name
    lead.last_error = ""
    lead.sent_at = timezone.now()
    lead.save()
    log_action(
        f"crs.lead_{lead.action}",
        obj=lead,
        changes={"lead_id": lead.pk, "adapter": adapter.name, "crs_id": lead.crs_lead_id},
    )
    if adapter.name == "zalobot":
        zalobot_handoff(lead.pk)
    return lead  # the owner was already told when the lead came in


def docs_sent(lead: CRSLead) -> list[str]:
    """Approved pilot documents whose link the AI already sent in this conversation."""
    docs = {
        "Đề cương đào tạo 1 trang": settings.ZALOBOT_DOC_OUTLINE_URL,
        "Checklist nhu cầu theo phòng ban": settings.ZALOBOT_DOC_CHECKLIST_URL,
    }
    if lead.conversation_id is None:
        return []
    sent = Message.objects.filter(
        tenant=lead.tenant,
        conversation_id=lead.conversation_id,
        direction=Message.Direction.OUTBOUND,
    ).values_list("content", flat=True)
    text = "\n".join(c or "" for c in sent)
    return [name for name, url in docs.items() if url and url in text]


def zalobot_handoff(lead_id: int) -> str:
    """Pilot: hand the lead to sales in the CRS once, then keep the AI quiet in that chat.

    booking -> "confirm the B2B time" task (no calendar yet: never told "booked");
    human / quote / call_now -> handoff ticket for the lead's owner (Quỳnh for new leads).
    Idempotent: the CRS dedupes by event id and ``handoff_status`` stops a second send here.
    """
    from apps.ai_engine import control

    lead = CRSLead.objects.select_related("tenant", "conversation").filter(pk=lead_id).first()
    if lead is None or lead.status != CRSLead.Status.SENT or lead.handoff_status == "sent":
        return ""
    config = CRSSettings.objects.for_tenant(lead.tenant).first()
    if config is None or not is_pilot(lead):
        return ""
    step = "human" if lead.call_now and lead.next_step in ("", "declined") else lead.next_step
    if step not in ("booking", *HANDOFF_REASONS):
        return ""
    adapter = get_adapter(config, lead)
    try:
        if step == "booking":
            task_id = adapter.booking_requested(lead)
        else:
            task_id = adapter.handoff(lead, HANDOFF_REASONS[step], docs_sent(lead))
    except CRSError as exc:
        lead.handoff_status = f"failed:{exc}"[:200]
        lead.save(update_fields=["handoff_status", "updated_at"])
        log_action("crs.handoff_failed", obj=lead, changes={"lead_id": lead.pk, "error": str(exc)})
        if exc.retry:
            from .tasks import zalobot_handoff_task

            zalobot_handoff_task.apply_async(args=[lead.pk], countdown=exc.retry_after or 120)
        return lead.handoff_status
    lead.handoff_status = "sent"
    lead.crs_task_id = task_id
    lead.save(update_fields=["handoff_status", "crs_task_id", "updated_at"])
    log_action(
        "crs.handoff_sent", obj=lead, changes={"lead_id": lead.pk, "step": step, "task": task_id}
    )
    if lead.conversation is not None:
        # Sales takes it from here: the AI stops answering and nurturing this chat.
        control.take_over(
            lead.conversation, minutes=settings.ZALOBOT_HANDOFF_PAUSE_HOURS * 60, auto=True
        )
    return "sent"


def test_mode(config: CRSSettings, lead: CRSLead | None = None) -> bool:
    """Test mode in force for this lead: the pilot has its own switch, so turning the pilot
    on for one channel never holds the tenant's other real leads."""
    if is_pilot(lead):
        return bool(getattr(settings, "ZALOBOT_TEST_MODE", True))
    return config.test_mode


def _hold(lead: CRSLead, reason: str) -> CRSLead:
    lead.status = CRSLead.Status.HELD
    lead.last_error = reason[:500]
    lead.save(update_fields=["status", "last_error", "updated_at"])
    log_action("crs.lead_held", obj=lead, changes={"lead_id": lead.pk, "reason": reason})
    return lead


def _returning(lead: CRSLead, config: CRSSettings | None) -> bool:
    """Phone already pushed to the CRS in use (mock test pushes do not count for a real CRS)."""
    earlier = (
        CRSLead.objects.for_tenant(lead.tenant)
        .filter(phone=lead.phone, status=CRSLead.Status.SENT)
        .exclude(pk=lead.pk)
    )
    if config is not None:
        earlier = earlier.filter(adapter=config.adapter)
    return earlier.exists()


def summary_text(lead: CRSLead, config: CRSSettings | None = None) -> str:
    held = lead.status == CRSLead.Status.HELD or (
        config is not None and test_mode(config, lead) and lead.data_origin != DataOrigin.DEMO
    )  # a SAVED lead has no CRS at all: handled first below
    if lead.status == CRSLead.Status.FAILED:
        head = "⚠️ Lead này CHƯA vào được CRS, anh nhập tay giúp em"
    elif lead.status == CRSLead.Status.SAVED:
        head = "🔔 Khách MỚI để lại số điện thoại trên Zalo"
    elif held:
        head = "🔔 Lead từ Zalo (chưa gửi CRS: đang chế độ thử)"
    elif _returning(lead, config):
        head = "🔔 Khách CŨ để lại SĐT, đang cập nhật ghi chú trong CRS"
    else:
        head = "🔔 Lead MỚI từ Zalo, đang gửi vào CRS"
    if lead.call_now:
        head += " · KHÁCH MUỐN ĐƯỢC GỌI NGAY"
    lines = [
        head + (" (lead mẫu)" if lead.data_origin == DataOrigin.DEMO else ""),
        f"Tên: {lead.full_name or '(chưa rõ)'}",
        f"SĐT: {lead.phone}",
    ]
    for label, value in (
        ("Công ty", lead.company),
        ("Chức vụ", lead.role),
        ("Nhu cầu", lead.need_group),
        ("Lĩnh vực", lead.field),
        ("Quy mô", lead.scale),
        ("Muốn giải quyết", lead.problem),
        ("Tóm tắt", lead.summary),
    ):
        if value:
            lines.append(f"{label}: {value}")
    lines.append(f"Nguồn: {lead.source} · {timezone.localtime(lead.captured_at):%H:%M %d/%m/%Y}")
    if lead.status in (CRSLead.Status.FAILED, CRSLead.Status.HELD) and lead.last_error:
        lines.append(f"Lý do: {lead.last_error[:150]}")
    return "\n".join(lines)


def notify_owner(lead: CRSLead, config: CRSSettings) -> str:
    """Tell the owner on Zalo (configured channel + their Zalo id); email as a fallback."""
    from apps.dashboard.notifications import notify

    text = summary_text(lead, config)
    status = _notify_zalo(config, text) if push_on(lead.tenant, config) else "zalo:off"
    if not status.startswith("zalo:ok") and config.notify_email:
        status += " | " + _notify_email(lead, config, text)
    notify(lead.tenant_id, "crs.lead", scope=lead, lead_id=lead.pk, status=lead.status)
    lead.notify_status = status[:200]
    CRSLead.objects.filter(pk=lead.pk).update(notify_status=lead.notify_status)
    log_action("crs.owner_notified", obj=lead, changes={"lead_id": lead.pk, "via": status})
    return status


def _notify_zalo(config: CRSSettings, text: str) -> str:
    from apps.channels.providers import get_provider

    channel = config.notify_channel
    if channel is None or not config.notify_zalo_user_id:
        return "zalo:not_configured"
    if channel.tenant_id != config.tenant_id:
        return "zalo:foreign_channel"
    provider = get_provider(channel)
    try:
        if hasattr(provider, "send_owner_notice"):
            # Personal Zalo: from this account to the owner's main account (anh Sơn, 06/12).
            result = provider.send_owner_notice(config.notify_zalo_user_id, text, configured=True)
            if result.ok or result.error != "not_owner_account":
                if result.ok:
                    _record_notice(channel, config.notify_zalo_user_id, text, result)
                return "zalo:ok" if result.ok else f"zalo:failed:{result.error}"[:120]
        result = provider.send_text(config.notify_zalo_user_id, text)
        if result.ok:
            _record_notice(channel, config.notify_zalo_user_id, text, result)
    except Exception as exc:  # noqa: BLE001 - notification is best effort
        logger.warning("CRS lead notification failed on channel %s", channel.pk, exc_info=True)
        return f"zalo:error:{exc}"[:120]
    return "zalo:ok" if result.ok else f"zalo:failed:{result.error}"[:120]


def notify_owner_zalo(config, text: str) -> str:
    """Public entry for other apps (urgent alerts, apps/ops): send ``text`` to the owner
    on Zalo. ``config`` needs ``tenant_id``, ``notify_channel`` and ``notify_zalo_user_id``."""
    return _notify_zalo(config, text)


def _record_notice(channel, recipient_id: str, text: str, result) -> None:
    """Store the notice as an app message in the owner's conversation on that channel.

    Zalo echoes every message the account sends; an unknown outbound echo reads as "the owner
    typed in Zalo" and pauses the AI in that chat (takeover, 06/12 incident). A stored copy
    with the same Zalo message id makes the echo a known duplicate instead.
    """
    import uuid

    from apps.contacts.models import Contact
    from apps.conversations.models import Conversation

    contact = Contact.objects.filter(
        tenant=channel.tenant, channel=channel, zalo_user_id=recipient_id
    ).first()
    if contact is None:
        return
    conversation = (
        Conversation.objects.for_tenant(channel.tenant)
        .filter(channel=channel, contact=contact)
        .order_by("-id")
        .first()
    )
    if conversation is None:
        return
    message_id = (result.message_id or "")[:100]
    if (
        message_id
        and Message.objects.filter(conversation=conversation, zalo_message_id=message_id).exists()
    ):
        return  # the echo was faster
    now = timezone.now()
    Message.objects.create(
        tenant=channel.tenant,
        conversation=conversation,
        direction=Message.Direction.OUTBOUND,
        content=text,
        is_ai_generated=True,
        zalo_message_id=message_id,
        zalo_timestamp=now,
        idempotency_key=f"out-crs-{uuid.uuid4()}",
        data_origin=conversation.data_origin,
    )


def _notify_email(lead: CRSLead, config: CRSSettings, text: str) -> str:
    emails = email_recipients(config)
    if not emails:
        return "email:no_owner_email"
    if settings.PUBLIC_BASE_URL:
        text += f"\n\nXem danh sách: {settings.PUBLIC_BASE_URL.rstrip('/')}/app/#/leads"
    sent = send_mail(
        subject=f"[{settings.PRODUCT_NAME}] Lead: {lead.full_name or lead.phone}",
        message=text,
        from_email=None,
        recipient_list=emails,
        fail_silently=True,
    )
    return "email:ok" if sent else "email:failed"
