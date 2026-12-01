from celery import shared_task


@shared_task
def purge_expired_emotional_task() -> int:
    """Remove EmotionalMemory rows whose TTL has expired. Run hourly via beat."""
    from .services import purge_expired_emotional

    return purge_expired_emotional()
