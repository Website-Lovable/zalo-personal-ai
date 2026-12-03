"""Two-machine mode: delayed replies lost with the old machine are re-queued, never doubled."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.test import override_settings
from django.utils import timezone

from apps.ai_engine import pipeline
from apps.ai_engine.models import AIReplyLog
from apps.ai_engine.recovery import requeue_stalled_replies
from apps.ai_engine.tasks import retry_auto_reply
from apps.conversations.services import SendFailed

pytestmark = pytest.mark.django_db
Outcome = AIReplyLog.Outcome


@pytest.fixture
def waiting_run(llm, inbound, monkeypatch, django_capture_on_commit_callbacks):
    monkeypatch.setattr(retry_auto_reply, "apply_async", lambda *a, **k: None)

    def refuse(*args, **kwargs):
        raise SendFailed("guard:too_fast: x", "", 5)

    monkeypatch.setattr(pipeline, "dispatch_reply", refuse)
    with django_capture_on_commit_callbacks(execute=True):
        pipeline.process_inbound_message(inbound().pk)
    monkeypatch.undo()
    run = AIReplyLog.objects.get()
    assert run.outcome == Outcome.RETRY_SCHEDULED and "retry:1" in run.reasons
    return run


def _age(run, minutes):
    AIReplyLog.objects.filter(pk=run.pk).update(
        updated_at=timezone.now() - timedelta(minutes=minutes)
    )


def test_stalled_reply_is_requeued_with_its_attempt(
    waiting_run, monkeypatch, django_capture_on_commit_callbacks
):
    queued = []
    monkeypatch.setattr(retry_auto_reply, "delay", lambda *a: queued.append(a))
    _age(waiting_run, 2)  # still inside its longest delay: leave it alone
    assert requeue_stalled_replies() == 0
    _age(waiting_run, 8)
    with django_capture_on_commit_callbacks(execute=True):
        assert requeue_stalled_replies() == 1
    assert queued == [(waiting_run.pk, 1)]
    _age(waiting_run, 30)  # too old to still make sense
    assert requeue_stalled_replies() == 0


def test_each_send_attempt_runs_once_in_cluster_mode(waiting_run, monkeypatch):
    sends = []
    monkeypatch.setattr(
        pipeline, "send_auto_reply", lambda run, attempt, delayed: sends.append(attempt) or run
    )
    with override_settings(CLUSTER_ENABLED=True, CLUSTER_NODE_NAME="A"):
        retry_auto_reply(waiting_run.pk, 1)
        assert retry_auto_reply(waiting_run.pk, 1) is None  # the duplicate copy
    assert sends == [1]
