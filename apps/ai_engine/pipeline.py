"""AI reply pipeline for one inbound message (Blueprint B4 steps [4]-[11]).

[4] permission check -> [5] memory -> [6] prompt -> [7] LLM -> [8] post-process and safety
-> post-LLM authority check -> [9]/[10] send (or approval queue / 'Chờ chủ gửi') -> [11] log
and schedule a memory update.

Runs in a Celery worker after the natural reply delay. Idempotent per inbound message
(``AIReplyLog`` is one-to-one with it). The AI only proposes: anything that is not a plain
``auto_reply`` becomes a draft for a person (CLAUDE.md rule 3).
"""

from __future__ import annotations

import copy
import json
import logging
import random
import time
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.channels.models import Channel, ChannelMode
from apps.conversations.models import Conversation, Message
from apps.conversations.services import ReplyNotAllowed, SendFailed, dispatch_reply
from apps.design import services as design
from apps.memory import services as memory
from apps.music import services as music
from apps.permissions import checker
from apps.permissions.models import ApprovalQueue
from common.audit import log_action
from common.exceptions import FeatureDisabledError

from . import brain524, guards524, media, poetry, routing, safety, skills, speech, style, websearch
from .llm import LLMError, generate_with_fallback, get_llm_provider, record_usage
from .models import AIControl, AIReplyLog, OwnerProfile
from .prompt import (
    LEAD_FIELDS,
    REACTIONS,
    REPLY_SCHEMA,
    assistant_name,
    build_prompt,
    calculations,
    contact_group,
    contact_layer,
    guard_context,
    last_photos,
    pending_inbound,
    photo_burst,
    speaks_as,
)

logger = logging.getLogger(__name__)
Outcome = AIReplyLog.Outcome
VIDEO_REPLY = "❤️"


def _extras(text: str) -> tuple[str, str]:
    """(reaction, sticker keyword) chosen by the model; ("", "") when absent or invalid."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return "", ""
    if not isinstance(data, dict):
        return "", ""
    reaction = str(data.get("reaction") or "")
    sticker = " ".join(str(data.get("sticker") or "").split())[:50]
    return (reaction if reaction in REACTIONS else ""), sticker


def _lead(text: str) -> dict:
    """The model's lead block, cleaned: {} unless it says the contact wants a consultation."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}
    lead = data.get("lead") if isinstance(data, dict) else None
    if not isinstance(lead, dict) or lead.get("wants_consultation") is not True:
        return {}
    cleaned = {k: " ".join(str(lead.get(k) or "").split())[:500] for k in LEAD_FIELDS}
    cleaned["gave_phone"] = bool(lead.get("gave_phone"))
    cleaned["call_now"] = lead.get("call_now") is True
    step = lead.get("next_step")
    cleaned["next_step"] = step if step in ("booking", "human", "quote", "declined") else ""
    return cleaned


def _own_names(conversation: Conversation) -> list[str]:
    """The assistant's own name, when this channel speaks openly as an assistant."""
    channel = conversation.channel
    control = AIControl.for_tenant(conversation.tenant)
    if speaks_as(channel) == AIControl.SpeakAs.OWNER:
        return []
    return [assistant_name(control, conversation.tenant, channel)]


def _lead_reaches_owner(conversation: Conversation) -> bool:
    from apps.integrations.crs import services as crs

    try:
        return crs.lead_reaches_owner(conversation)
    except Exception:  # noqa: BLE001 - when unsure, keep the handoff
        logger.exception("CRS check failed for conversation %s", conversation.pk)
        return False


def _handed_over(conversation: Conversation, lead: dict) -> bool:
    """This chat's case reaches the owner now, or did within the last lead window."""
    from apps.integrations.crs import services as crs

    if lead and _lead_reaches_owner(conversation):
        return True
    try:
        return crs.recently_captured(conversation)
    except Exception:  # noqa: BLE001 - when unsure, let a person look
        logger.exception("CRS check failed for conversation %s", conversation.pk)
        return False


def _parse_reply(text: str) -> tuple[str, float, bool, list[str]]:
    try:
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError
    except (TypeError, ValueError):
        # Not JSON (should not happen with structured outputs): treat as plain text and let a
        # person check it.
        return text, 0.0, False, []
    try:
        confidence = float(data.get("confidence") or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    intents = [str(i)[:40] for i in (data.get("detected_intents") or [])][:10]
    return (
        str(data.get("reply") or ""),
        max(0.0, min(1.0, confidence)),
        bool(data.get("needs_human")),
        intents,
    )


BUSINESS_HANDOFF_REASONS = frozenset({"final_price", "business_commitment", "accept_work"})
# Contacts the owner does business with. With everyone else (family, friends, people not yet
# classified) a "business" handoff from the model is a misread personal plan.
BUSINESS_RELATIONSHIPS = frozenset({"customer", "partner"})
# Handoffs a consultant channel covers by passing the lead (CRS + owner's Zalo) on: the
# customer wants a call / a person / the job taken on. Upset, price, payment, legal and
# personal-data handoffs still wait for the owner.
LEAD_HANDLED_REASONS = frozenset({"urgent", "asks_for_person", "accept_work"})


def _handoff_reason(text: str) -> str:
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return ""
    reason = str(data.get("handoff_reason") or "") if isinstance(data, dict) else ""
    return reason[:40] if reason and reason != "none" else ""


def _rate_limited(conversation: Conversation, now) -> str | None:
    sent = Message.objects.for_tenant(conversation.tenant).filter(
        direction=Message.Direction.OUTBOUND, is_ai_generated=True, was_approved__isnull=True
    )
    per_channel = sent.filter(
        conversation__channel=conversation.channel, created_at__gte=now - timedelta(hours=1)
    ).count()
    if per_channel >= settings.AI_MAX_AUTO_REPLIES_PER_CHANNEL_HOUR:
        return "rate_limited:channel"
    per_conversation = sent.filter(
        conversation=conversation, created_at__gte=now - timedelta(minutes=10)
    ).count()
    if per_conversation >= settings.AI_MAX_AUTO_REPLIES_PER_CONVERSATION_10MIN:
        return "rate_limited:conversation"
    return None


def _create_approval(conversation, message, draft, confidence, decision) -> ApprovalQueue:
    kind = (
        ApprovalQueue.Kind.ESCALATION
        if decision.action == checker.ESCALATE
        else ApprovalQueue.Kind.DRAFT
    )
    approval = ApprovalQueue.objects.create(
        tenant=conversation.tenant,
        source=ApprovalQueue.Source.INBOUND_REPLY,
        kind=kind,
        message=message,
        conversation=conversation,
        contact=conversation.contact,
        proposed_response=draft,
        ai_confidence=confidence,
        reasons=decision.reasons,
        owner_staff_ref=conversation.contact.owner_staff_ref,
        expires_at=timezone.now() + timedelta(hours=settings.APPROVAL_EXPIRY_HOURS),
        data_origin=message.data_origin,
    )
    log_action(
        f"approval.created.{kind}",
        obj=approval,
        changes={"reasons": decision.reasons, "owner_staff_ref": approval.owner_staff_ref},
    )
    return approval


def _finish(run: AIReplyLog, outcome: str, decision=None, **fields) -> AIReplyLog:
    run.outcome = outcome
    if decision is not None:
        run.decision = decision.action
        run.reasons = decision.reasons
        run.matched_rule = decision.rule
    for key, value in fields.items():
        setattr(run, key, value)
    run.save()
    return run


def _claim(message: Message) -> AIReplyLog | None:
    try:
        with transaction.atomic():
            return AIReplyLog.objects.create(
                tenant=message.tenant,
                conversation=message.conversation,
                inbound_message=message,
                outcome=Outcome.SKIPPED,
                reasons=["in_progress"],
                data_origin=message.data_origin,
            )
    except IntegrityError:
        return None  # another worker already handles this message


@dataclass
class Draft:
    draft: str = ""
    confidence: float = 0.0
    model: str = ""
    intents: list[str] = field(default_factory=list)
    reaction: str = ""
    sticker: str = ""
    # Need summary for the owner's CRM (prompt.LEAD_SCHEMA); {} when the model gave none.
    lead: dict = field(default_factory=dict)
    # Picture the model wants to send after the text (apps/design.services.parse_request).
    image: dict = field(default_factory=dict)
    # Song to record and send after the lyrics (apps/music.services.parse_request).
    song: dict = field(default_factory=dict)


def watch_videos(pending: list[Message]) -> list:
    """Frames + speech of the latest videos the contact sent (bộ não mục 5)."""
    clips = [m for m in pending if m.message_type == Message.MessageType.VIDEO]
    if not clips or not settings.AI_VIDEO_ENABLED:
        return []
    tenant_id = clips[-1].tenant_id
    left = skills.remaining(tenant_id, skills.VIDEO)
    take = (
        settings.AI_VIDEO_MAX_PER_TURN
        if left is None
        else min(left, settings.AI_VIDEO_MAX_PER_TURN)
    )
    if take <= 0:
        return []
    from . import video

    views = [video.watch(m.attachment) for m in clips[-take:]]
    skills.record_use(tenant_id, skills.VIDEO, sum(1 for v in views if v.seen))
    return views


def _remember_photos(prompt, recent: list[Message], result_text: str) -> None:
    """Keep the model's one-line note on the photos it saw (``image_note``) with the photo
    message, so later turns know what the photo showed instead of a bare "[Ảnh]"."""
    if not prompt.messages or not prompt.messages[-1].images:
        return
    try:
        note = json.loads(result_text).get("image_note")
    except (TypeError, ValueError, AttributeError):
        return
    note = safety.mask_sensitive(" ".join(str(note or "").split()))[:300]
    burst = photo_burst(recent)
    if not note or not burst:
        return
    photo = burst[-1]
    attachment = dict(photo.attachment or {})
    if attachment.get("ai_note"):
        return
    attachment["ai_note"] = note
    Message.objects.filter(pk=photo.pk).update(attachment=attachment)


def _known_amounts(conversation: Conversation, profile, pending: list[Message]) -> str:
    """Money amounts a natural-style reply may state without the owner's approval.

    Always the owner profile (price ranges, Quy chế v3). Outside customers and partners also
    the contact's own amounts and the exact results computed from them (bill splits, interest,
    discounts: anh Sơn 07/12/2026). With customers a computed amount can look like a quote,
    so it still waits for the owner (CLAUDE.md rule 3)."""
    known = profile.custom_knowledge if profile else ""
    if brain524.enabled(conversation.tenant):
        known = ""  # V5.24: the owner's price list is never something to repeat
    if conversation.contact.relationship_type in BUSINESS_RELATIONSHIPS:
        return known
    texts = [m.content or "" for m in pending]
    return "\n".join([known, *texts, *calculations(texts)])


def _reply(conversation: Conversation, prompt, volatile: str, purpose: str, route=None):
    route = route or routing.main_route("default")
    result, key_source = generate_with_fallback(
        "main",
        conversation.tenant,
        prompt.messages,
        system=volatile,
        cacheable_system=prompt.stable,
        max_tokens=route.max_tokens,
        model=route.model,
        json_schema=REPLY_SCHEMA,
        effort=route.effort,
        thinking=route.thinking,
    )
    record_usage(conversation.tenant, result, purpose=purpose, key_source=key_source)
    if route.kind == "fast" and (result.refused or result.stop_reason == "max_tokens"):
        # The fast model has no server-side refusal fallback: answer on the main model.
        return _reply(conversation, prompt, volatile, purpose, routing.main_route("fast_retry"))
    return result


def _web_query(text: str) -> str:
    """The lookup the model asked for in 'web_query' ('' for none)."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    return " ".join(str(data.get("web_query") or "").split())


def generate_draft(conversation: Conversation, decision: checker.Decision, now=None) -> Draft:
    """Steps [5]-[8] plus the post-LLM authority check. Tightens ``decision`` in place.

    Raises ``LLMError`` when the provider fails.
    """
    context = memory.get_context(conversation)
    pending = pending_inbound(context.recent)
    videos = watch_videos(pending)
    only_videos = pending and all(m.message_type == Message.MessageType.VIDEO for m in pending)
    if only_videos and not any(v.seen for v in videos):
        # The video could not be watched (switched off, too big, no ffmpeg, download failed):
        # a heart, like a person who saw it, nothing invented.
        decision.reasons.append("video_heart")
        if conversation.channel.is_personal:
            return Draft("", 0.95, "", ["video"], reaction="heart")  # a real "thả tim"
        return Draft(VIDEO_REPLY, 0.95, "", ["video"])
    if videos:
        decision.reasons.append("video_watched" if any(v.seen for v in videos) else "video_unseen")
    prompt = build_prompt(conversation, context, now, videos=videos)
    if not prompt.messages:
        decision.tighten(checker.ESCALATE, "nothing_to_answer")
        return Draft()
    route = routing.pick(conversation, prompt, pending, videos)
    decision.reasons.append("model_fast" if route.kind == "fast" else f"model_main:{route.reason}")
    result = _reply(conversation, prompt, prompt.volatile, "reply", route)
    if result.refused:
        decision.tighten(checker.ESCALATE, "model_refused")
        return Draft(model=result.model)
    query = _web_query(result.text)
    if query and websearch.enabled() and skills.allowed(conversation.tenant, skills.WEB_SEARCH):
        # Bộ não V5.5: the model asked for a public fact; look it up and write the reply again.
        tenant = conversation.tenant
        found = websearch.lookup(
            tenant, query, websearch.owner_context(tenant), contact=conversation.contact
        )
        if found is not None and not found["cached"]:
            skills.record_use(tenant, skills.WEB_SEARCH)
        decision.reasons.append(
            "web_search_failed"
            if found is None
            else ("web_search_cached" if found["cached"] else "web_search")
        )
        volatile = prompt.volatile + "\n\n" + websearch.prompt_block(found)
        result = _reply(conversation, prompt, volatile, "reply_web", route)
        if result.refused:
            decision.tighten(checker.ESCALATE, "model_refused")
            return Draft(model=result.model)
    text, confidence, needs_human, intents = _parse_reply(result.text)
    _remember_photos(prompt, context.recent, result.text)
    asked = [m.content for m in context.recent if m.direction == Message.Direction.INBOUND]
    raw_text = text
    text, poem_reasons = poetry.polish(
        text,
        result.text,
        "\n".join(asked[-6:]),
        get_llm_provider("main", tenant=conversation.tenant),
        conversation.tenant,
    )
    decision.reasons += poem_reasons
    poem_text = text
    text, format_reasons = style.polish(
        text,
        result.text,
        "\n".join(asked[-3:]),
        get_llm_provider("main", tenant=conversation.tenant),
        conversation.tenant,
    )
    decision.reasons += format_reasons
    control = AIControl.for_tenant(conversation.tenant)
    as_owner = speaks_as(conversation.channel) == AIControl.SpeakAs.OWNER
    held: list[str] = []
    if brain524.enabled(conversation.tenant):
        text, guard_reasons = guards524.polish(
            text, context.recent, pending, **guard_context(conversation)
        )
        held = guards524.needs_owner(
            text,
            pending,
            as_owner=as_owner,
            disclose=control.disclose_ai_when_asked,
            family=contact_layer(conversation) == "family",
            recent=context.recent,
        )
        decision.reasons += guard_reasons + held
    profile = OwnerProfile.objects.filter(tenant=conversation.tenant).first()
    natural = control.handoff_style == AIControl.HandoffStyle.NATURAL
    reaction, sticker = _extras(result.text)
    personal = conversation.channel.is_personal
    if not personal or not settings.AI_STICKERS_ENABLED:
        sticker = ""
    if not text.strip() and reaction and not personal:
        text = REACTIONS[reaction][1]  # no reactions on this channel: send the emoji instead
    consultant = speaks_as(conversation.channel) == AIControl.SpeakAs.CONSULTANT
    if not text.strip() and reaction:
        out = safety.OutputCheck("", [])  # a reaction alone ("thả tim") is a full answer
    else:
        out = safety.check_output(
            text,
            max_chars=settings.AI_MAX_REPLY_CHARS,
            extra_topics=list(profile.topics_to_avoid or []) if profile else [],
            price_range_from=_known_amounts(conversation, profile, pending) if natural else None,
            own_names=_own_names(conversation),
            no_prices=brain524.enabled(conversation.tenant),
            asked_price=safety.about_price("\n".join(m.content or "" for m in pending)),
        )
    reason = _handoff_reason(result.text)
    lead = _lead(result.text)
    if (
        consultant
        and needs_human
        and reason in LEAD_HANDLED_REASONS
        and lead
        and _lead_reaches_owner(conversation)
    ):
        # The lead push + Zalo notice to the owner is the handover; the customer gets
        # "đã chuyển Thầy Sơn, Thầy sẽ gọi lại" instead of silence (anh Sơn, 07/12/2026).
        decision.reasons.append(f"lead_handoff:{reason}")
        needs_human = False
    if (
        natural
        and needs_human
        and reason in BUSINESS_HANDOFF_REASONS
        and conversation.contact.relationship_type not in BUSINESS_RELATIONSHIPS
    ):
        # Quy chế v3: price, delivery/refund/warranty and taking on work are business
        # matters. Outside business contacts the model sometimes reads a plan ("tối nay đi xem
        # phim") as one; answer it instead. Real price/payment/legal words are still caught
        # by the keyword checks before and after the model.
        decision.reasons.append(f"ignored_handoff:{reason}")
        needs_human = False
    if (
        brain524.enabled(conversation.tenant)
        and not needs_human
        and guards524.claims_handoff(text)
        and not _handed_over(conversation, lead)
    ):
        # V5.25 10.2: "đã chuyển" must be true. Nothing reached a person, so one reads it first.
        held.append("false_handoff_claim")
        decision.reasons.append("false_handoff_claim")
    if held:
        needs_human, reason = True, "other"
    checker.check_after_llm(
        decision, flags=out.flags, confidence=confidence, needs_human=needs_human
    )
    if needs_human and reason:
        # Shown to the owner next to the draft: why the AI asked for a person.
        decision.tighten(checker.ESCALATE, f"handoff:{reason}")
    image = design.parse_request(result.text) if design.enabled_for(conversation) else {}
    if image.get("kind") == "poem" and "poem_fixed" in poem_reasons:
        # The poster carries the corrected verses, same as the message text.
        image["text"] = _polished_verse(raw_text, poem_text, result.text) or image["text"]
    if image.pop("use_photo", False):
        # The contact's own photo goes into the design (bộ não V5.3): the photos this turn is
        # about, else the last ones they sent in the recent chat.
        photos = photo_burst(context.recent) or last_photos(context.recent)
        image["photo_urls"] = [
            media.photo_links(m) for m in photos[-settings.AI_IMAGE_MAX_PHOTOS :]
        ]
        decision.reasons.append("design_with_photo" if photos else "design_photo_missing")
    song = music.parse_request(result.text) if music.enabled_for(conversation) else {}
    return Draft(out.text, confidence, result.model, intents, reaction, sticker, lead, image, song)


def _polished_verse(before: str, after: str, result_text: str) -> str:
    """The verse lines of ``after`` that replaced the poem of ``before`` (poetry.polish)."""
    _, verse = poetry.poem_of(result_text)
    old_lines, new_lines = before.split("\n"), after.split("\n")
    span = poetry._span(old_lines, verse) if verse else None
    if span is None:
        return ""
    first, last = span
    tail = len(old_lines) - last - 1
    return "\n".join(new_lines[first : len(new_lines) - tail])


def preview(conversation: Conversation) -> tuple[checker.Decision, Draft]:
    """Dry run for the owner: what would the AI answer to the latest message? Sends nothing."""
    latest = (
        Message.objects.for_tenant(conversation.tenant)
        .filter(conversation=conversation, direction=Message.Direction.INBOUND)
        .order_by("-id")
        .first()
    )
    if latest is None:
        return checker.Decision(action=checker.NO_REPLY, reasons=["no_inbound_message"]), Draft()
    decision = checker.check_before_llm(latest, conversation)
    if decision.skip or decision.action == checker.NO_REPLY:
        return decision, Draft()
    return decision, generate_draft(conversation, decision)


class _DiscardPreview(Exception):
    """Raised inside preview_text's transaction so the test records are never kept."""


def preview_text(tenant, channel, text: str, relationship: str = "unknown", name: str = ""):
    """Thử AI: what would the AI answer a new contact who sends ``text`` on ``channel``?

    Builds a throw-away contact + conversation + message inside a transaction that is always
    rolled back, so nothing is stored or sent (LLM token usage of the test is not counted
    either). Returns ``(decision, draft, would_answer)``; ``would_answer`` is False when the
    checks before the model would keep the AI silent (emergency stop, channel off...), in
    which case the draft shows what it would say once they are lifted.
    Raises ``LLMError`` when the provider fails.
    """
    from uuid import uuid4

    from apps.contacts.models import Contact
    from common.models import DataOrigin

    result = {}
    tag = uuid4().hex[:12]
    now = timezone.now()
    try:
        with transaction.atomic():
            contact = Contact.objects.create(
                tenant=tenant,
                channel=channel,
                zalo_user_id=f"preview-{tag}",
                display_name=(name or "").strip() or "Khách thử",
                relationship_type=relationship,
                has_messaged_first=True,
                data_origin=DataOrigin.DEMO,
            )
            conversation = Conversation.objects.create(
                tenant=tenant,
                channel=channel,
                contact=contact,
                last_message_at=now,
                data_origin=DataOrigin.DEMO,
            )
            message = Message.objects.create(
                tenant=tenant,
                conversation=conversation,
                direction=Message.Direction.INBOUND,
                content=text,
                idempotency_key=f"preview:{tag}",
                data_origin=DataOrigin.DEMO,
            )
            conversation = Conversation.objects.select_related("contact", "channel", "tenant").get(
                pk=conversation.pk
            )
            decision = checker.check_before_llm(message, conversation, now=now)
            would_answer = not decision.skip and decision.action != checker.NO_REPLY
            drafting = decision if would_answer else checker.Decision(action=checker.AUTO)
            draft = generate_draft(conversation, drafting, now=now)
            if not would_answer:
                decision.reasons += [r for r in drafting.reasons if r not in decision.reasons]
            result = {"decision": decision, "draft": draft, "would_answer": would_answer}
            raise _DiscardPreview
    except _DiscardPreview:
        pass
    return result["decision"], result["draft"], result["would_answer"]


def process_inbound_message(message_id: int) -> AIReplyLog | None:
    message = (
        Message.objects.select_related(
            "tenant", "conversation__contact__channel", "conversation__channel"
        )
        .filter(pk=message_id, direction=Message.Direction.INBOUND)
        .first()
    )
    if message is None:
        return None
    run = _claim(message)
    if run is None:
        return None
    try:
        return _run(run, message)
    except Exception as exc:  # noqa: BLE001 - never leave a message silently unanswered
        logger.exception("AI pipeline failed for message %s", message.pk)
        return _finish(run, Outcome.FAILED, reasons=["internal_error"], error=repr(exc)[:500])


def _flag_hot_lead(conversation: Conversation, message: Message, now) -> None:
    """Quy chế Zalo AI v3 #6: tag the conversation so the owner sees it right away."""
    if conversation.is_hot_lead:
        return
    keyword = safety.hot_lead_keyword(message.content or "")
    if not keyword:
        return
    conversation.is_hot_lead = True
    conversation.hot_lead_keyword = keyword
    conversation.hot_lead_at = now
    conversation.save(update_fields=["is_hot_lead", "hot_lead_keyword", "hot_lead_at"])
    log_action(
        "lead.hot_detected",
        obj=conversation,
        changes={"keyword": keyword, "message_id": message.pk},
    )


_TIER2_RULES = [
    # (keyword tuple, reply) — very simple first-pass rules when LLM is down.
    (("giá", "bao nhiêu", "chi phí"), "Bạn đợi mình xác nhận giá chính xác nhé 🙏"),
    (("giờ mở cửa", "mấy giờ", "địa chỉ"), "Mình sẽ trả lời ngay khi kiểm tra lại thông tin ạ."),
    (("cảm ơn", "thanks", "thank"), "Cảm ơn bạn! Mình sẽ hỗ trợ thêm nếu cần 😊"),
]


def _tier2_reply(message: Message) -> str:
    """Return a simple rule-based reply when LLM is unavailable, or '' if no rule matches."""
    text = (message.content or "").lower()
    for keywords, reply in _TIER2_RULES:
        if any(k in text for k in keywords):
            return reply
    return ""


def _llm_retry_delays() -> list[int]:
    """Seconds to wait before each new try of a failed model call (AI_LLM_RETRY_DELAYS)."""
    delays = []
    for part in str(settings.AI_LLM_RETRY_DELAYS or "").split(","):
        part = part.strip()
        if part.isdigit():
            delays.append(int(part))
    return delays


def _llm_fallback(
    run: AIReplyLog,
    message: Message,
    conversation: Conversation,
    decision: checker.Decision,
    error: str,
    kind: str = "other",
) -> AIReplyLog:
    """3-tier fallback when generate_draft() raises LLMError.

    Tier 1 (normal LLM) already failed.
    Tier 2: attempt a basic rule-based reply; send it automatically if the channel supports it.
    Tier 3: send LLM_FALLBACK_TIER3_MSG to the contact + notify owner by email.
    If sending is not allowed (non-auto action), falls back to the approval queue.
    """
    from django.conf import settings

    decision.tighten(checker.ESCALATE, "llm_error")
    # Why, in a word the owner's screen can explain (billing = API credit used up).
    decision.tighten(checker.ESCALATE, f"llm_error:{kind}")

    tier2 = _tier2_reply(message) if settings.LLM_FALLBACK_TIER2_ENABLED else ""
    tier3_msg = settings.LLM_FALLBACK_TIER3_MSG

    # Try tier-2 then tier-3 auto send regardless of the tightened decision,
    # because the fallback is an override — the LLM failure already determined
    # we cannot do a full AI reply, so we bypass the ESCALATE action here.
    can_auto = not _rate_limited(conversation, timezone.now())
    if can_auto:
        for reply_text, tier_name in [(tier2, "tier2"), (tier3_msg, "tier3")]:
            if not reply_text:
                continue
            try:
                dispatch_reply(conversation, reply_text, is_ai_generated=True)
                from common.tasks import notify_llm_down

                notify_llm_down.delay(conversation.tenant_id, error, kind)
                return _finish(
                    run,
                    Outcome.SENT,
                    decision,
                    draft=reply_text,
                    confidence=0.1,
                    error=f"llm_error:{error[:300]}",
                )
            except (SendFailed, ReplyNotAllowed):
                pass
            except Exception:  # noqa: BLE001
                logger.exception(
                    "LLM fallback send failed (%s) for message %s", tier_name, message.pk
                )

    # Tier-3 email even when we couldn't send to contact.
    from common.tasks import notify_llm_down

    notify_llm_down.delay(conversation.tenant_id, error, kind)

    approval = _create_approval(conversation, message, tier3_msg or "", 0.0, decision)
    return _finish(run, Outcome.FAILED, decision, error=error[:500], approval=approval)


def _switched_off(conversation: Conversation) -> bool:
    """The channel's AI was switched off while the model was thinking: keep no draft either."""
    return Channel.objects.filter(pk=conversation.channel_id, mode=ChannelMode.OFF).exists()


def _run(run: AIReplyLog, message: Message) -> AIReplyLog:
    conversation = message.conversation
    now = timezone.now()

    if conversation.channel.ai_off:
        # Before anything that costs money or shows on Zalo (speech to text, hot-lead alert,
        # the gift thank-you heart): the owner wants no AI at all on this account.
        return _finish(run, Outcome.SKIPPED, reasons=["channel_ai_off"])

    newer = Message.objects.filter(
        conversation=conversation, direction=Message.Direction.INBOUND, id__gt=message.id
    ).exists()
    if newer:
        # A burst of messages: answer once, to the latest one (it sees the whole burst).
        return _finish(run, Outcome.SKIPPED, reasons=["superseded"])

    # Voice -> text first, so the hot-lead, safety and handoff checks read what was said.
    heard = speech.transcribe_pending(conversation)
    if heard and message.message_type == Message.MessageType.AUDIO:
        message.refresh_from_db(fields=["content", "attachment"])

    _flag_hot_lead(conversation, message, now)

    # Khách vừa nhận quà và chỉ nói lời cảm ơn: thả tim + một câu chốt rồi khép lại, không
    # soạn thêm câu trả lời nào (anh Sơn 16/12/2026, bộ não V5.18). Khách hỏi sang tư vấn,
    # khóa học, phần mềm hay giải pháp AI thì KHÔNG vào đây - luồng tư vấn chạy tiếp.
    from apps.gifts import closing as gift_closing

    if gift_closing.enabled() and gift_closing.handle_thanks(message, conversation):
        return _finish(run, Outcome.SKIPPED, reasons=["gift_thanks_closed"])

    decision = checker.check_before_llm(message, conversation, now=now)
    if decision.skip:
        return _finish(run, Outcome.SKIPPED, decision)
    if decision.action == checker.NO_REPLY:
        return _finish(run, Outcome.NOT_REPLIED, decision)

    delays = _llm_retry_delays()
    for attempt in range(len(delays) + 1):
        trial = copy.deepcopy(decision)
        try:
            drafted = generate_draft(conversation, trial, now)
            break
        except LLMError as exc:
            kind = getattr(exc, "kind", "other")
            logger.warning(
                "LLM failed for message %s (attempt %s, %s): %s", message.pk, attempt + 1, kind, exc
            )
            if not getattr(exc, "retryable", False) or attempt == len(delays):
                if attempt:
                    decision.reasons.append(f"llm_retried:{attempt}")
                if _switched_off(conversation):
                    decision.reasons.append("late:channel_ai_off")
                    return _finish(run, Outcome.SKIPPED, decision)
                return _llm_fallback(run, message, conversation, decision, str(exc), kind)
        # A short outage (network, overload, rate limit): wait and try again before a person
        # has to step in (anh Sơn 09/12/2026, Phan Quỳnh went to "Cần người xử lý").
        time.sleep(delays[attempt])
        if Message.objects.filter(
            conversation=conversation, direction=Message.Direction.INBOUND, id__gt=message.id
        ).exists():
            # A newer message arrived meanwhile; its own run answers the whole burst.
            return _finish(run, Outcome.SKIPPED, reasons=["superseded"])
    decision = trial
    if attempt:
        decision.reasons.append(f"llm_retried:{attempt}")
    if _switched_off(conversation):
        decision.reasons.append("late:channel_ai_off")
        return _finish(run, Outcome.SKIPPED, decision)
    if drafted.lead:
        _capture_lead(conversation, message, drafted.lead)
    draft, confidence = drafted.draft, drafted.confidence
    if not draft and drafted.reaction:
        draft_for_person = REACTIONS[drafted.reaction][1]
    else:
        draft_for_person = draft

    if decision.action == checker.AUTO:
        limited = _rate_limited(conversation, now)
        if limited:
            decision.tighten(checker.APPROVAL, limited)

    common = {
        "model": drafted.model,
        "confidence": confidence,
        "draft": draft,
        "intents": drafted.intents,
        "reaction": drafted.reaction,
        "sticker": drafted.sticker,
    }
    if decision.action != checker.AUTO:
        common["draft"] = draft_for_person
        approval = _create_approval(conversation, message, draft_for_person, confidence, decision)
        outcome = (
            Outcome.ESCALATED if decision.action == checker.ESCALATE else Outcome.NEED_APPROVAL
        )
        _schedule_memory_update(conversation)
        return _finish(run, outcome, decision, approval=approval, **common)

    _finish(run, Outcome.SKIPPED, decision, **common)  # persist draft before sending
    design.record_request(run, conversation, drafted.image)
    music.record_request(run, conversation, drafted.song)
    return send_auto_reply(run)


def _capture_lead(conversation: Conversation, message: Message, lead: dict) -> None:
    """Hand the need summary to the CRS connector (plain code, no extra LLM call).

    Never breaks the reply: the connector is optional and off by default.
    """
    from apps.integrations.crs import services as crs

    try:
        crs.capture_lead(conversation, message, lead)
    except Exception:  # noqa: BLE001 - the reply matters more than the CRM copy
        logger.exception("CRS lead capture failed for message %s", message.pk)


#: Send refusals worth a later retry carry ``SendFailed.retry_after``: the personal channel's
#: pacing guard (``guard:min_gap``, ``guard:too_fast``, ``guard:rate_minute`` ...) and provider
#: rate limits. A restriction sign always stops (``restricted:``), and so do the guard's hard
#: stops below, even if a retry delay were attached by mistake.
_NO_RETRY_PREFIXES = ("restricted:",)
_HARD_GUARD_REASONS = frozenset(
    {
        "feature_disabled",
        "global_stop",
        "channel_stop",
        "channel_not_active",
        "risk_not_acknowledged",
        "unknown_contact",
        "not_allowed",
        "no_inbound",
        "reply_window_passed",
    }
)
MAX_SEND_ATTEMPTS = 3


def _retryable(error: str, retry_after) -> bool:
    """A temporary refusal the pipeline should wait out instead of handing it to a person.

    Before this fix every ``guard:`` refusal went straight to the approval queue, so a reply
    held back for a few seconds by the minimum gap between two sends (or the per-minute cap)
    never went out by itself.
    """
    if not retry_after or error.startswith(_NO_RETRY_PREFIXES):
        return False
    if error.startswith("guard:"):
        reason = error[len("guard:") :].split(":", 1)[0].strip()
        if reason in _HARD_GUARD_REASONS:
            return False
    # A long wait (outside the send window, daily cap) is a person's call, as before.
    return int(retry_after) <= settings.AI_SEND_RETRY_MAX_DELAY_SECONDS


def _superseded(run: AIReplyLog) -> bool:
    """A newer inbound message arrived while this reply waited; its own run answers both."""
    return Message.objects.filter(
        conversation_id=run.conversation_id,
        direction=Message.Direction.INBOUND,
        id__gt=run.inbound_message_id,
    ).exists()


def human_compose_seconds(text: str, *, heavy: bool = False, is_stranger: bool = False) -> float:
    """V5.13 (anh Sơn 16/12/2026): how long a real person takes to read and type ``text``.

    A short read (``AI_PERSONAL_REPLY_READ_MIN/MAX_SECONDS``), then the characters at
    ``AI_PERSONAL_REPLY_CHARS_PER_SECOND`` with +/- ``AI_PERSONAL_REPLY_JITTER`` randomness:
    few words go out fast, many words take longer. Making a picture, a poem, a song, watching a
    video or looking something up (``heavy``) adds ``AI_PERSONAL_REPLY_HEAVY_EXTRA_MIN/MAX``.
    Capped at ``AI_PERSONAL_REPLY_MAX_SECONDS`` (heavy: ``AI_PERSONAL_REPLY_HEAVY_MAX_SECONDS``).
    """
    rnd = random.uniform  # noqa: S311 - cosmetic delay
    read = rnd(
        settings.AI_PERSONAL_REPLY_READ_MIN_SECONDS, settings.AI_PERSONAL_REPLY_READ_MAX_SECONDS
    )
    jitter = max(0.0, settings.AI_PERSONAL_REPLY_JITTER)
    typing = typing_seconds(text) * rnd(1 - jitter, 1 + jitter)
    total = read + typing
    cap = settings.AI_PERSONAL_REPLY_MAX_SECONDS
    if heavy:
        total += rnd(
            settings.AI_PERSONAL_REPLY_HEAVY_EXTRA_MIN_SECONDS,
            settings.AI_PERSONAL_REPLY_HEAVY_EXTRA_MAX_SECONDS,
        )
        cap = settings.AI_PERSONAL_REPLY_HEAVY_MAX_SECONDS
    if is_stranger:
        total = max(total, settings.AI_PERSONAL_REPLY_STRANGER_MIN_SECONDS)
    return min(total, cap) if cap else total


def typing_seconds(text: str) -> float:
    """Seconds a person needs to type ``text`` on a phone (no randomness)."""
    return len(text or "") / max(0.5, settings.AI_PERSONAL_REPLY_CHARS_PER_SECOND)


def _personal_human_delay(
    text: str,
    received_at=None,
    now=None,
    *,
    is_stranger: bool = False,
    heavy: bool = False,
) -> int:
    """Seconds to wait before sending ``text`` on personal Zalo (Kickoff 3 #3).

    V4.5 (owner's request 01/12, bộ não mục 5.1 hàng 8 — replaces the fixed "giây 60" of
    V1/PR#28): a randomised delay instead of one fixed second. A single short reply goes out
    in ``AI_PERSONAL_REPLY_SINGLE_MIN/MAX_SECONDS``; a longer reply that needed more thought
    (by character count) takes ``AI_PERSONAL_REPLY_THOUGHT_MIN/MAX_SECONDS``. A stranger
    (unknown relationship) never gets a reply sooner than
    ``AI_PERSONAL_REPLY_STRANGER_MIN_SECONDS``.

    ``AI_PERSONAL_REPLY_AT_SECONDS`` is kept as an explicit legacy override: when set above
    0 it fixes the delay at that many seconds after the contact's message arrived, as before.
    """
    elapsed = 0.0
    if received_at is not None:
        elapsed = ((now or timezone.now()) - received_at).total_seconds()
    legacy_target = settings.AI_PERSONAL_REPLY_AT_SECONDS
    if legacy_target:
        return max(settings.ZALO_PERSONAL_MIN_REPLY_DELAY_SECONDS, int(legacy_target - elapsed))
    if settings.AI_PERSONAL_REPLY_PACE_BY_LENGTH:
        # V5.13: the time the model took counts as "reading", but once the draft is ready the
        # customer still sees "typing..." for a share of the typing time, so a long reply never
        # pops out right after a slow model.
        target = human_compose_seconds(text, heavy=heavy, is_stranger=is_stranger)
        share = max(0.0, min(1.0, settings.AI_PERSONAL_REPLY_TYPING_AFTER_DRAFT_SHARE))
        floor = max(settings.ZALO_PERSONAL_MIN_REPLY_DELAY_SECONDS, typing_seconds(text) * share)
        limit = (
            settings.AI_PERSONAL_REPLY_HEAVY_MAX_SECONDS
            if heavy
            else settings.AI_PERSONAL_REPLY_MAX_SECONDS
        )
        if limit:
            floor = min(floor, limit)
        return int(round(max(floor, target - elapsed)))
    if settings.AI_PERSONAL_REPLY_SINGLE_MAX_SECONDS:
        needs_thought = len(text or "") > settings.AI_PERSONAL_REPLY_THOUGHT_CHAR_THRESHOLD
        if needs_thought:
            low = settings.AI_PERSONAL_REPLY_THOUGHT_MIN_SECONDS
            high = settings.AI_PERSONAL_REPLY_THOUGHT_MAX_SECONDS
        else:
            low = settings.AI_PERSONAL_REPLY_SINGLE_MIN_SECONDS
            high = settings.AI_PERSONAL_REPLY_SINGLE_MAX_SECONDS
        if is_stranger:
            low = max(low, settings.AI_PERSONAL_REPLY_STRANGER_MIN_SECONDS)
            high = max(high, low)
        target = random.randint(low, high) if high > low else low  # noqa: S311 - cosmetic delay
        return max(settings.ZALO_PERSONAL_MIN_REPLY_DELAY_SECONDS, int(target - elapsed))
    try:
        from apps.channels.providers.personal_unofficial.limits import human_delay_seconds
    except ImportError:  # Phase 2b not installed
        return 0
    return max(0, int(human_delay_seconds(text)))


def _consulting_in_progress(conversation: Conversation) -> bool:
    """A customer past the first exchange on a consultant channel (V5.0 Phần 5.2.4)."""
    if speaks_as(conversation.channel) != AIControl.SpeakAs.CONSULTANT:
        return False
    if contact_group(conversation)[:1] in ("N", "B"):
        return False
    inbound = conversation.messages.filter(direction=Message.Direction.INBOUND).count()
    return inbound >= 2


# Reply-log reasons that mean the AI did slow work for this reply (V5.13).
_HEAVY_REASONS = ("poem_", "video_watched", "web_search", "design_")


def _heavy_request(run: AIReplyLog, reasons: list[str]) -> bool:
    """A picture, poem, song, watched video or web lookup: a person would take longer."""
    if any(str(r).startswith(_HEAVY_REASONS) for r in reasons):
        return True
    from apps.design.models import DesignImage
    from apps.music.models import Song

    return (
        DesignImage.objects.filter(reply_log=run).exists()
        or Song.objects.filter(reply_log=run).exists()
    )


def typing_plan(text: str, send_in: int) -> list[int]:
    """Countdowns (seconds) at which to show "typing...", refreshed every pulse until the send.

    V5.13: "typing..." shows for the whole wait, from right after the draft until the send, so
    the customer sees the AI is writing and waits. Before V5.13 it started only as long before
    the send as the reply takes to type.
    """
    if send_in <= 0:
        return []
    pulse = max(1, settings.ZALO_PERSONAL_TYPING_PULSE_SECONDS)
    if settings.AI_PERSONAL_REPLY_PACE_BY_LENGTH:
        return list(range(0, send_in, pulse))
    cps = max(1, settings.ZALO_PERSONAL_TYPING_CHARS_PER_SECOND)
    typing_for = min(send_in, max(2, round(len(text or "") / cps)))
    pulse = max(1, settings.ZALO_PERSONAL_TYPING_PULSE_SECONDS)
    return list(range(send_in - typing_for, send_in, pulse))


def _show_typing(conversation: Conversation) -> None:
    """Best-effort "typing..." indicator so a reply looks human. Never breaks the send."""
    try:
        from apps.channels.providers.personal_unofficial.adapter import get_adapter
    except ImportError:  # Phase 2b not installed
        return
    try:
        get_adapter().typing(conversation.channel, conversation.contact.zalo_user_id)
    except Exception:  # noqa: BLE001 - cosmetic only
        logger.debug("typing indicator failed for conversation %s", conversation.pk, exc_info=True)


def _personal_adapter():
    try:
        from apps.channels.providers.personal_unofficial.adapter import get_adapter
    except ImportError:  # Phase 2b not installed
        return None
    return get_adapter()


def _react(conversation: Conversation, message: Message, reaction: str) -> bool:
    """Drop a Zalo reaction on the contact's message. Cosmetic: never breaks the reply."""
    adapter = _personal_adapter()
    if adapter is None or not (message.zalo_message_id and message.zalo_cli_message_id):
        return False
    try:
        return bool(
            adapter.react(
                conversation.channel,
                conversation.contact.zalo_user_id,
                message.zalo_message_id,
                message.zalo_cli_message_id,
                REACTIONS[reaction][0],
            )
        )
    except Exception:  # noqa: BLE001 - cosmetic only
        logger.debug("reaction failed for conversation %s", conversation.pk, exc_info=True)
        return False


def _send_sticker(conversation: Conversation, keyword: str) -> bool:
    """Send one Zalo sticker after the text and keep a copy in the conversation."""
    adapter = _personal_adapter()
    if adapter is None:
        return False
    try:
        message_id = adapter.send_sticker(
            conversation.channel, conversation.contact.zalo_user_id, keyword
        )
    except Exception:  # noqa: BLE001 - cosmetic only
        logger.debug("sticker failed for conversation %s", conversation.pk, exc_info=True)
        return False
    if not message_id:
        return False
    Message.objects.get_or_create(
        idempotency_key=f"zalo:{conversation.channel_id}:outbound:{message_id}"[:255],
        defaults={
            "tenant": conversation.tenant,
            "conversation": conversation,
            "direction": Message.Direction.OUTBOUND,
            "content": keyword,
            "message_type": Message.MessageType.STICKER,
            "is_ai_generated": True,
            "zalo_message_id": message_id[:100],
            "zalo_timestamp": timezone.now(),
            "data_origin": conversation.data_origin,
        },
    )
    return True


def _schedule_typing(run: AIReplyLog, countdowns: list[int]) -> None:
    from .tasks import show_typing

    for countdown in countdowns:
        if countdown <= 0:
            _show_typing(run.conversation)
        else:
            transaction.on_commit(
                lambda c=countdown: show_typing.apply_async((run.pk,), countdown=c)
            )


def show_typing_for(run: AIReplyLog) -> bool:
    """One "typing..." pulse while a reply waits; nothing once it was sent or superseded."""
    if run.outcome != Outcome.RETRY_SCHEDULED or _superseded(run):
        return False
    if run.conversation.channel.ai_off:
        return False
    _show_typing(run.conversation)
    return True


def _schedule_send(run: AIReplyLog, attempt: int, countdown: int):
    from .tasks import retry_auto_reply

    transaction.on_commit(
        lambda: retry_auto_reply.apply_async((run.pk, attempt), countdown=countdown)
    )


def send_auto_reply(run: AIReplyLog, attempt: int = 0, *, delayed: bool = False) -> AIReplyLog:
    """Send the draft of an ``auto_reply`` run. Re-checks every switch first.

    Personal Zalo channels first wait a human-like delay for the reply text. A refusal that
    says "try again in N seconds" (``SendFailed.retry_after``) is retried up to
    ``MAX_SEND_ATTEMPTS`` times; anything else becomes a draft for a person.
    """
    conversation = Conversation.objects.select_related("tenant", "channel", "contact").get(
        pk=run.conversation_id
    )
    message = run.inbound_message
    decision = checker.Decision(action=run.decision or checker.AUTO, reasons=list(run.reasons))
    decision.rule = run.matched_rule
    if not delayed and conversation.channel.is_personal:
        wait = _personal_human_delay(
            run.draft,
            received_at=message.created_at,
            is_stranger=conversation.contact.relationship_type == "unknown",
            heavy=(heavy := _heavy_request(run, decision.reasons)),
        )
        if heavy:
            decision.reasons.append("heavy_delay")
        cap = settings.AI_CONSULTANT_MAX_DELAY_SECONDS
        if heavy and cap:
            cap = max(cap, settings.AI_PERSONAL_REPLY_HEAVY_MAX_SECONDS)
        if cap and wait > cap and _consulting_in_progress(conversation):
            # V5.0 Phần 5.2.4: a customer mid-consultation is not kept waiting minutes.
            wait = max(settings.ZALO_PERSONAL_MIN_REPLY_DELAY_SECONDS, cap)
            decision.reasons.append("consult_delay_cap")
        if wait:
            decision.reasons.append("human_delay")
            _finish(run, Outcome.RETRY_SCHEDULED, decision)
            if run.draft:  # a reaction alone needs no "typing..."
                _schedule_typing(run, typing_plan(run.draft, wait))
            _schedule_send(run, attempt, wait)
            return run
    # Last check right before sending: the emergency stop or a takeover may have happened
    # while the model was thinking or while a retry was waiting.
    late = checker.skip_reason(conversation)
    if late:
        decision.reasons.append(f"late:{late}")
        return _finish(run, Outcome.SKIPPED, decision)
    if delayed and _superseded(run):
        decision.reasons.append("late:superseded")
        return _finish(run, Outcome.SKIPPED, decision)
    if run.reaction and conversation.channel.is_personal:
        if _react(conversation, message, run.reaction):
            decision.reasons.append(f"reaction:{run.reaction}")
    if not run.draft:
        if run.reaction:
            decision.reasons.append("reaction_only")
            return _finish(run, Outcome.SENT, decision, error="")
        decision.tighten(checker.APPROVAL, "empty")
        approval = _create_approval(conversation, message, "", run.confidence or 0.0, decision)
        return _finish(run, Outcome.NEED_APPROVAL, decision, approval=approval)
    try:
        sent = dispatch_reply(conversation, run.draft, reply_to=message, is_ai_generated=True)
    except ReplyNotAllowed:
        decision.reasons.append("contact_not_allowed")
        return _finish(run, Outcome.NOT_REPLIED, decision)
    except (SendFailed, FeatureDisabledError) as exc:
        error = str(exc)[:500]
        retry_after = getattr(exc, "retry_after", None)
        if attempt + 1 < MAX_SEND_ATTEMPTS and _retryable(error, retry_after):
            from .tasks import retry_auto_reply

            decision.reasons.append(f"retry:{attempt + 1}")
            _finish(run, Outcome.RETRY_SCHEDULED, decision, error=error)
            transaction.on_commit(
                lambda: retry_auto_reply.apply_async(
                    (run.pk, attempt + 1), countdown=int(retry_after)
                )
            )
            return run
        decision.tighten(checker.APPROVAL, "send_failed")
        approval = _create_approval(
            conversation, message, run.draft, run.confidence or 0.0, decision
        )
        approval.send_error = error
        approval.save(update_fields=["send_error", "updated_at"])
        return _finish(run, Outcome.FAILED, decision, error=error, approval=approval)
    if sent.message is not None:
        Message.objects.filter(pk=sent.message.pk).update(ai_confidence=run.confidence)
        sent.message.ai_confidence = run.confidence
        log_action("ai.auto_reply_sent", obj=sent.message, changes={"reasons": decision.reasons})
        outcome = Outcome.SENT
        if run.sticker and conversation.channel.is_personal and settings.AI_STICKERS_ENABLED:
            if _send_sticker(conversation, run.sticker):
                decision.reasons.append("sticker")
        if conversation.channel.is_personal and design.after_text_sent(run):
            decision.reasons.append("image")
        if conversation.channel.is_personal and music.after_text_sent(run):
            decision.reasons.append("song")
    else:
        outcome = Outcome.QUEUED_FOR_OWNER
    _schedule_memory_update(conversation)
    return _finish(run, outcome, decision, output_message=sent.message, error="")


def _schedule_memory_update(conversation: Conversation):
    from .tasks import update_conversation_memory

    transaction.on_commit(lambda: update_conversation_memory.delay(conversation.pk))
