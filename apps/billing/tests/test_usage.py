"""Lượt AI theo gói mua (apps/billing/usage.py): đếm, trần, tiến trình qua gói, cách ly tenant."""

from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.ai_engine.models import LLMUsage
from apps.billing import services, usage

pytestmark = pytest.mark.django_db


def _record(tenant, purpose="reply", key_source="platform", when=None):
    row = LLMUsage.objects.create(
        tenant=tenant,
        provider="anthropic",
        model="claude-test",
        purpose=purpose,
        key_source=key_source,
        input_tokens=10,
        output_tokens=10,
    )
    if when is not None:
        LLMUsage.objects.filter(pk=row.pk).update(created_at=when)
    return row


def test_turns_used_counts_only_reply_and_group_reply(tenant_a):
    _record(tenant_a, purpose="reply")
    _record(tenant_a, purpose="group_reply")
    _record(tenant_a, purpose="reply_web")  # rides on the "reply" turn, not counted again
    _record(tenant_a, purpose="memory")  # background, not a customer-facing turn
    assert usage.turns_used(tenant_a) == 2


def test_turns_used_ignores_tenant_owned_keys(tenant_a):
    """BYOK gateway (việc 2): a turn on the tenant's own key never counts against their quota."""
    _record(tenant_a, purpose="reply", key_source="platform")
    _record(tenant_a, purpose="reply", key_source="tenant")
    assert usage.turns_used(tenant_a) == 1


def test_turns_used_ignores_other_months(tenant_a):
    now = timezone.now()
    _record(tenant_a, purpose="reply", when=now)
    _record(tenant_a, purpose="reply", when=now - timedelta(days=45))
    assert usage.turns_used(tenant_a, now=now) == 1


def test_turns_used_is_isolated_per_tenant(tenant_a, tenant_b):
    _record(tenant_a, purpose="reply")
    _record(tenant_b, purpose="reply")
    _record(tenant_b, purpose="reply")
    assert usage.turns_used(tenant_a) == 1
    assert usage.turns_used(tenant_b) == 2


def test_turn_limit_follows_tier_and_tenant_override(tenant_a):
    tenant_a.subscription_tier = "basic"
    tenant_a.save(update_fields=["subscription_tier"])
    assert usage.turn_limit(tenant_a) == 200
    tenant_a.subscription_tier = "pro"
    tenant_a.save(update_fields=["subscription_tier"])
    assert usage.turn_limit(tenant_a) == 1500
    tenant_a.settings = {"limits": {"max_ai_turns_month": 10}}
    tenant_a.save(update_fields=["settings"])
    assert usage.turn_limit(tenant_a) == 10


def test_over_limit_false_when_unlimited(tenant_a):
    tenant_a.settings = {"limits": {"max_ai_turns_month": None}}
    tenant_a.save(update_fields=["settings"])
    for _ in range(5):
        _record(tenant_a, purpose="reply")
    assert usage.over_limit(tenant_a) is False


def test_over_limit_true_at_the_cap(tenant_a):
    tenant_a.settings = {"limits": {"max_ai_turns_month": 2}}
    tenant_a.save(update_fields=["settings"])
    _record(tenant_a, purpose="reply")
    assert usage.over_limit(tenant_a) is False
    _record(tenant_a, purpose="reply")
    assert usage.over_limit(tenant_a) is True


def test_state_reports_used_limit_remaining(tenant_a):
    tenant_a.settings = {"limits": {"max_ai_turns_month": 5}}
    tenant_a.save(update_fields=["settings"])
    _record(tenant_a, purpose="reply")
    state = usage.state(tenant_a)
    assert state == {
        "used": 1,
        "limit": 5,
        "remaining": 4,
        "over": False,
        "period_start": state["period_start"],
        "tier_name": "Base",
    }


def test_notify_ai_turn_limit_sends_once_per_period(tenant_a, owner_a, settings):
    owner_a.email = "owner@a.test"
    owner_a.save()
    settings.SIGNUP_NOTIFY_EMAILS = []
    tenant_a.settings = {"limits": {"max_ai_turns_month": 1}}
    tenant_a.save(update_fields=["settings"])
    _record(tenant_a, purpose="reply")

    assert services.notify_ai_turn_limit() == 1
    assert len(mail.outbox) == 1
    assert "hết lượt AI" in mail.outbox[0].subject

    mail.outbox.clear()
    assert services.notify_ai_turn_limit() == 0  # already notified this month
    assert len(mail.outbox) == 0


def test_notify_ai_turn_limit_skips_tenants_under_cap(tenant_a, owner_a):
    owner_a.email = "owner@a.test"
    owner_a.save()
    assert services.notify_ai_turn_limit() == 0
    assert len(mail.outbox) == 0
