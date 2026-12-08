"""Celery tasks of the AI engine."""

from __future__ import annotations

from celery import shared_task


@shared_task(ignore_result=True)
def process_inbound_message(message_id: int):
    from .pipeline import process_inbound_message as run

    result = run(message_id)
    return result.outcome if result else None


@shared_task(ignore_result=True)
def retry_auto_reply(run_id: int, attempt: int):
    from common.cluster import claim_once

    from .models import AIReplyLog
    from .pipeline import send_auto_reply

    run = AIReplyLog.objects.filter(pk=run_id, outcome=AIReplyLog.Outcome.RETRY_SCHEDULED).first()
    if run is None:
        return None
    # Two-machine mode: a copy of this job may exist on each machine (left behind / re-queued
    # after a takeover). Only the first copy of each (run, attempt) may send.
    if not claim_once(f"ai-send:{run_id}:{attempt}"):
        return None
    return send_auto_reply(run, attempt, delayed=True).outcome


@shared_task(ignore_result=True)
def show_typing(run_id: int):
    from .models import AIReplyLog
    from .pipeline import show_typing_for

    run = AIReplyLog.objects.select_related("conversation").filter(pk=run_id).first()
    return show_typing_for(run) if run is not None else False


@shared_task(ignore_result=True)
def update_conversation_memory(conversation_id: int):
    from apps.conversations.models import Conversation
    from apps.memory.services import update_memory

    conversation = (
        Conversation.objects.select_related("tenant", "contact").filter(pk=conversation_id).first()
    )
    if conversation is None:
        return False
    return update_memory(conversation)


@shared_task(ignore_result=True)
def expire_approvals():
    from apps.memory.services import purge_expired_short_term
    from apps.permissions.services import expire_overdue

    return {"approvals_expired": expire_overdue(), "short_term_purged": purge_expired_short_term()}


@shared_task(ignore_result=True)
def refresh_knowledge_sites():
    """Bộ não V5.6: read the owners' websites that are due (weekly) into owner knowledge."""
    from .knowledge import refresh_all

    return refresh_all()


@shared_task(ignore_result=True)
def refresh_owner_site(profile_id: int):
    """Read one owner's website now (the owner just saved a new address)."""
    from .knowledge import refresh
    from .models import OwnerProfile

    profile = OwnerProfile.objects.filter(pk=profile_id).first()
    return refresh(profile, force=True) if profile else False
