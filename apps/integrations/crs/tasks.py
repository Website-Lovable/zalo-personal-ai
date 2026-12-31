"""Celery task: push one captured lead to CRS (retries are scheduled by the service)."""

from __future__ import annotations

from celery import shared_task


@shared_task(ignore_result=True)
def push_lead_task(lead_id: int):
    from .services import push_lead

    push_lead(lead_id)


@shared_task(ignore_result=True)
def notify_lead_task(lead_id: int):
    from .services import notify_new_lead

    notify_new_lead(lead_id)


@shared_task(ignore_result=True)
def zalobot_handoff_task(lead_id: int):
    from .services import zalobot_handoff

    zalobot_handoff(lead_id)


@shared_task(ignore_result=True)
def capture_typed_phone_task(message_id: int):
    from .services import capture_typed_phone

    capture_typed_phone(message_id)
