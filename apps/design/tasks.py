"""Celery tasks of image design."""

from __future__ import annotations

from celery import shared_task


@shared_task(ignore_result=True)
def make_and_send_image(design_id: int):
    from common.cluster import claim_once

    from .services import make_and_send

    # Two-machine mode: only one copy of the job may draw and send.
    if not claim_once(f"design-image:{design_id}"):
        return None
    design = make_and_send(design_id)
    return design.status if design else None
