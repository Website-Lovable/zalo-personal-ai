"""Celery tasks of song recording."""

from __future__ import annotations

from celery import shared_task


@shared_task(ignore_result=True)
def make_and_send_song(song_id: int):
    from common.cluster import claim_once

    from .services import make_and_send

    # Two-machine mode: only one copy of the job may record and send.
    if not claim_once(f"music-song:{song_id}"):
        return None
    song = make_and_send(song_id)
    return song.status if song else None
