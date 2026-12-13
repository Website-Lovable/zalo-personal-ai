"""Dashboard background jobs (Celery beat)."""

import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(ignore_result=True)
def send_weekly_value_emails() -> dict:
    """Monday 08:00: last week's value email to every active tenant's owners."""
    from apps.accounts.models import Tenant

    from .value import send_weekly_email

    counts: dict[str, int] = {}
    for tenant in Tenant.objects.filter(is_active=True).iterator():
        try:
            status = send_weekly_email(tenant)
        except Exception:  # noqa: BLE001 - one tenant must not stop the others
            logger.exception("weekly value email failed for tenant %s", tenant.pk)
            status = "error"
        counts[status] = counts.get(status, 0) + 1
    return counts
