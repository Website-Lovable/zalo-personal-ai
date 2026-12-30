"""Authority / permission checker (Blueprint B3 #6, B4 step [4]).

``check_before_llm`` decides whether the AI may act on an inbound message at all and, if so,
the strictest action allowed: auto_reply < need_approval < escalate < do_not_reply.
``check_after_llm`` can only make that decision stricter (Kickoff 4: the LLM never decides
to send when a rule says ``need_approval``).

Order of precedence (first match wins for "skip"; for actions the strictest wins):
1. Platform switch, tenant emergency stop, channel paused, conversation AI off / taken over.
2. Contact may not receive a reply (do_not_reply, consent withdrawn, personal channel and the
   contact has not written first).
3. Active PermissionRules by priority (first rule whose conditions all match).
4. Otherwise the strictest default of the contact's groups, else the contact's own setting.
   A contact nobody has set ("Theo chế độ kênh") follows the channel: auto_reply on an
   auto channel, need_approval otherwise.
5. Floors that rules cannot lower: sensitive topics (price, contract, money, owner's
   topics_to_avoid) -> need_approval; contact asks for a person or sends non-text -> escalate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time

from django.conf import settings
from django.utils import timezone

from apps.ai_engine import safety
from apps.channels.models import Channel, ChannelMode
from apps.contacts.models import ContactReplyPermission

from .models import PermissionRule, RuleAction

AUTO = RuleAction.AUTO_REPLY.value
APPROVAL = RuleAction.NEED_APPROVAL.value
ESCALATE = RuleAction.ESCALATE.value
NO_REPLY = RuleAction.DO_NOT_REPLY.value

_STRICTNESS = {AUTO: 0, APPROVAL: 1, ESCALATE: 2, NO_REPLY: 3}


def stricter(a: str, b: str) -> str:
    return a if _STRICTNESS[a] >= _STRICTNESS[b] else b


@dataclass
class Decision:
    action: str = AUTO
    skip: bool = False  # True = AI does nothing (not even a draft)
    reasons: list[str] = field(default_factory=list)
    rule: PermissionRule | None = None

    def tighten(self, action: str, reason: str):
        if _STRICTNESS[action] > _STRICTNESS[self.action]:
            self.action = action
        if reason not in self.reasons:
            self.reasons.append(reason)

    @property
    def needs_draft(self) -> bool:
        return not self.skip and self.action in (AUTO, APPROVAL, ESCALATE)


def _in_time_range(now: time, start: time, end: time) -> bool:
    if start <= end:
        return start <= now <= end
    return now >= start or now <= end  # overnight window, e.g. 22:00-07:00


def rule_matches(rule: PermissionRule, contact, text: str, now: time, group_ids) -> bool:
    if rule.contact_group_id and rule.contact_group_id not in group_ids:
        return False
    if rule.relationship_type and rule.relationship_type != contact.relationship_type:
        return False
    if rule.time_range_start and rule.time_range_end:
        if not _in_time_range(now, rule.time_range_start, rule.time_range_end):
            return False
    if rule.keyword_triggers:
        if not any(safety._has(text, str(k).strip()) for k in rule.keyword_triggers if k):
            return False
    return True


def skip_reason(conversation, *, now=None) -> str | None:
    """Why the AI must stay silent in this conversation right now (None = may act)."""
    from apps.ai_engine.models import AIControl

    if not settings.AI_ENGINE_ENABLED:
        return "ai_engine_disabled"
    if AIControl.for_tenant(conversation.tenant).emergency_stop:
        return "emergency_stop"
    from apps.billing import free_period
    from apps.billing import usage as billing_usage

    if free_period.is_over(conversation.tenant, now):
        return "free_period_ended"
    if billing_usage.over_limit(conversation.tenant):
        return "ai_turn_limit_reached"
    if not conversation.tenant.is_active:
        return "tenant_inactive"
    channel = conversation.channel
    if not channel.is_active or channel.status != Channel.Status.ACTIVE:
        return "channel_not_active"
    if channel.ai_off:
        return "channel_ai_off"
    if not conversation.ai_enabled:
        return "conversation_ai_off"
    if conversation.status != conversation.Status.ACTIVE:
        return "conversation_not_active"
    if conversation.takeover_active(now):
        return "human_takeover"
    return None


def check_before_llm(message, conversation, *, now=None) -> Decision:
    now = now or timezone.now()
    reason = skip_reason(conversation, now=now)
    if reason:
        return Decision(action=NO_REPLY, skip=True, reasons=[reason])

    contact = conversation.contact
    if not contact.can_receive_reply():
        return Decision(action=NO_REPLY, reasons=["contact_not_allowed"])

    text = message.content or ""
    group_ids = set(contact.groups.values_list("id", flat=True))
    local_now = timezone.localtime(now).time()

    decision = Decision()
    rules = PermissionRule.objects.for_tenant(conversation.tenant).filter(is_active=True)
    for rule in rules.order_by("-priority", "id"):
        if rule_matches(rule, contact, text, local_now, group_ids):
            decision.action = rule.action
            decision.rule = rule
            decision.reasons.append(f"rule:{rule.pk}")
            break
    else:
        group_defaults = list(contact.groups.values_list("default_permission", flat=True))
        if group_defaults:
            action = group_defaults[0]
            for other in group_defaults[1:]:
                action = stricter(action, other)
            decision.action = action
            decision.reasons.append("group_default")
        elif contact.reply_permission == ContactReplyPermission.FOLLOW_CHANNEL:
            auto = conversation.channel.mode == ChannelMode.AUTO
            decision.action = AUTO if auto else APPROVAL
            decision.reasons.append("channel_mode")
        else:
            decision.action = contact.reply_permission
            decision.reasons.append("contact_default")

    if decision.action == NO_REPLY:
        return decision

    natural = _natural_handoff(conversation.tenant)
    heard = (message.attachment or {}).get("stt") == "ok"  # a transcribed voice reads as text
    if (message.message_type != message.MessageType.TEXT and not heard) or not text.strip():
        if natural:
            # Quy chế v3: acknowledge an image/sticker/voice and ask what it is about.
            decision.reasons.append(f"non_text:{message.message_type}")
        else:
            decision.tighten(ESCALATE, f"non_text:{message.message_type}")
    if safety.asks_for_human(text):
        decision.tighten(ESCALATE, "handoff_requested")
    profile_topics = _topics_to_avoid(conversation.tenant)
    for topic in safety.sensitive_topics(text, profile_topics):
        if natural and topic in safety.PRICE_RANGE_TOPICS:
            decision.reasons.append(f"price_range:{topic}")  # answered from the profile range
            continue
        decision.tighten(APPROVAL, f"sensitive:{topic}")
    return decision


def check_after_llm(decision: Decision, *, flags: list[str], confidence: float, needs_human):
    """Post-LLM authority check. Only ever makes the decision stricter."""
    for flag in flags:
        decision.tighten(APPROVAL, f"output:{flag}")
    if needs_human:
        decision.tighten(ESCALATE, "model_needs_human")
    if confidence < settings.AI_MIN_AUTO_CONFIDENCE:
        decision.tighten(APPROVAL, "low_confidence")
    return decision


def _natural_handoff(tenant) -> bool:
    from apps.ai_engine.models import AIControl

    style = AIControl.objects.filter(tenant=tenant).values_list("handoff_style", flat=True)
    return (style.first() or AIControl.HandoffStyle.NATURAL) == AIControl.HandoffStyle.NATURAL


def _topics_to_avoid(tenant) -> list[str]:
    from apps.ai_engine.models import OwnerProfile

    profile = OwnerProfile.objects.filter(tenant=tenant).first()
    return list(profile.topics_to_avoid or []) if profile else []


def matches_everything(rule: PermissionRule) -> bool:
    """True when a rule has no condition at all, so it matches every inbound message."""
    return not (
        rule.contact_group_id
        or rule.relationship_type
        or (rule.time_range_start and rule.time_range_end)
        or [k for k in (rule.keyword_triggers or []) if str(k).strip()]
    )


def shadow_map(rules) -> dict[int, str]:
    """``{rule id: name of the rule above it that already answers every message}``.

    ``check_before_llm`` takes the first matching rule by ``(-priority, id)``, so an
    unconditional rule makes every active rule below it dead. Nothing in the UI used to say
    so, which is how a tenant could add a rule that never ran (UI review 23/12).
    """
    blocker = None
    out: dict[int, str] = {}
    for rule in sorted(rules, key=lambda r: (-(r.priority or 0), r.pk or 0)):
        if not rule.is_active:
            continue
        if blocker is not None:
            out[rule.pk] = blocker.name
        elif matches_everything(rule):
            blocker = rule
    return out
