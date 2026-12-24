"""Who inside a tenant may see which customer data.

Tenant scoping (``common/tenancy.py``) keeps tenant A away from tenant B. This module is the
second wall, between members of the same tenant:

- owner and admin see everything in their tenant;
- team_lead, staff and viewer see a conversation when at least one of these holds:
  the channel was granted to them (``ChannelMember``), the conversation is assigned to them,
  or they are the staff in charge of the contact (``owner_staff_ref`` == ``User.staff_ref``).

Everything derived from a conversation or contact follows the same rule. Every endpoint that
returns such data MUST pass its queryset through ``visible_to``, on top of the tenant filter.
A model without a rule raises ``LookupError`` instead of being returned unfiltered.
"""

from __future__ import annotations

from django.apps import apps
from django.db.models import CharField, Q, QuerySet, Value
from django.db.models.functions import Cast, Concat

from .rbac import role_at_least


def sees_all(user) -> bool:
    return role_at_least(user.role, "admin")


def _granted_channels(user) -> QuerySet:
    model = apps.get_model("accounts", "ChannelMember")
    return model.objects.filter(user=user).order_by().values("channel_id")


def _staff_q(user, field: str) -> Q:
    """Blank refs never match: most users and contacts have none."""
    return Q(**{field: user.staff_ref}) if user.staff_ref else Q(pk__in=[])


def _conversation_q(user, path: str = "") -> Q:
    return (
        Q(**{f"{path}channel__in": _granted_channels(user)})
        | Q(**{f"{path}assigned_to": user})
        | _staff_q(user, f"{path}contact__owner_staff_ref")
    )


def _contact_q(user, path: str = "") -> Q:
    # Subquery, not a join: a contact with several conversations must not appear twice.
    assigned = (
        apps.get_model("conversations", "Conversation")
        .objects.filter(assigned_to=user)
        .order_by()
        .values("contact_id")
    )
    return (
        Q(**{f"{path}channel__in": _granted_channels(user)})
        | Q(**{f"{path}pk__in": assigned})
        | _staff_q(user, f"{path}owner_staff_ref")
    )


def _conversation_or_contact_q(user) -> Q:
    """Rows linked to a conversation, or only to a contact when there is no conversation."""
    return _conversation_q(user, "conversation__") | (
        Q(conversation__isnull=True) & _contact_q(user, "contact__")
    )


def _alert_q(user) -> Q:
    """Urgent alerts name the customer; ``key`` says which conversation/approval they are about."""

    def keys(prefix: str, app: str, model: str) -> QuerySet:
        rows = apps.get_model(app, model).objects.filter(tenant_id=user.tenant_id)
        key = Concat(Value(prefix), Cast("pk", CharField()), output_field=CharField())
        return visible_to(user, rows).order_by().annotate(alert_key=key).values("alert_key")

    return (
        Q(kind="channel_down")
        | Q(key__in=keys("conv:", "conversations", "Conversation"))
        | Q(key__in=keys("approval:", "permissions", "ApprovalQueue"))
    )


def _by_conversation(user) -> Q:
    return _conversation_q(user, "conversation__")


RULES = {
    "conversations.Conversation": _conversation_q,
    "conversations.Message": _by_conversation,
    "conversations.PendingOwnerSend": _by_conversation,
    "ai_engine.AIReplyLog": _by_conversation,
    "design.DesignImage": _by_conversation,
    "music.Song": _by_conversation,
    "contacts.Contact": _contact_q,
    "memory.LongTermMemory": lambda user: _contact_q(user, "contact__"),
    # Items handed to a staff member stay visible to them (Kickoff 2.0 #2).
    "permissions.ApprovalQueue": lambda user: (
        _conversation_or_contact_q(user) | _staff_q(user, "owner_staff_ref")
    ),
    "crs.CRSLead": _conversation_or_contact_q,
    "zalo_groups.ZaloGroup": lambda user: Q(channel__in=_granted_channels(user)),
    "zalo_groups.GroupReplyDraft": lambda user: Q(group__channel__in=_granted_channels(user)),
    "gifts.GiftRequest": lambda user: Q(group__channel__in=_granted_channels(user)),
    "ops.UrgentAlert": _alert_q,
}


def visible_to(user, queryset: QuerySet) -> QuerySet:
    """Narrow a tenant-scoped queryset to the rows this member may see."""
    label = queryset.model._meta.label
    if label not in RULES:
        raise LookupError(f"No visibility rule for {label}")
    if sees_all(user):
        return queryset
    return queryset.filter(RULES[label](user))


def can_see(user, label: str, pk) -> bool:
    """Same rule for one record, by model label (used by the live notifications)."""
    if sees_all(user):
        return True
    rows = apps.get_model(label).objects.filter(pk=pk, tenant_id=user.tenant_id)
    return visible_to(user, rows).exists()
