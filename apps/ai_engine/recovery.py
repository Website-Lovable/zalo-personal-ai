"""Re-queue delayed AI replies whose Celery job was lost.

Personal-Zalo replies wait 5 s - 5 min in a Celery countdown job before they go out. That job
lives in the local Redis of the machine that scheduled it, so it is lost when that machine
dies and the other one takes over (two-machine mode, common/cluster.py). The new active
machine calls ``requeue_stalled_replies`` once: every reply still "waiting to send" well past
its longest possible delay, and not too old to still make sense, is queued again. The send
itself re-checks every switch, skips replies a newer message has superseded, and
``retry_auto_reply`` claims each (run, attempt) once, so nothing goes out twice.
"""

from __future__ import annotations

import re
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import AIReplyLog

MAX_AGE = timedelta(minutes=20)


def _attempt(run: AIReplyLog) -> int:
    for reason in reversed(run.reasons or []):
        match = re.fullmatch(r"retry:(\d+)", str(reason))
        if match:
            return int(match.group(1))
    return 0


def requeue_stalled_replies(now=None) -> int:
    from .tasks import retry_auto_reply

    now = now or timezone.now()
    # V5.9 cut the human delay to seconds; keep the old 5 min floor so a send waiting out a
    # guard refusal or an LLM retry (10 s, 30 s) is not requeued while its own task is due.
    longest = max(
        settings.AI_PERSONAL_REPLY_THOUGHT_MAX_SECONDS,
        settings.AI_PERSONAL_REPLY_HEAVY_MAX_SECONDS,
        settings.AI_PERSONAL_REPLY_AT_SECONDS,
        300,
    )
    stalled_before = now - timedelta(seconds=longest + 60)
    runs = AIReplyLog.objects.filter(
        outcome=AIReplyLog.Outcome.RETRY_SCHEDULED,
        updated_at__lt=stalled_before,
        updated_at__gte=now - MAX_AGE,
    ).only("pk", "reasons")
    count = 0
    for run in runs:
        pk, attempt = run.pk, _attempt(run)
        transaction.on_commit(lambda pk=pk, attempt=attempt: retry_auto_reply.delay(pk, attempt))
        count += 1
    return count
