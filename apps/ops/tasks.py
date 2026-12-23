"""Celery jobs of the health page and urgent alerts."""

from __future__ import annotations

from celery import shared_task


@shared_task(ignore_result=True)
def send_alert_zalo(alert_id: int):
    from .alerts import send_zalo
    from .models import UrgentAlert

    alert = UrgentAlert.objects.select_related("tenant").filter(pk=alert_id).first()
    if alert is None:
        return None
    status = send_zalo(alert)
    UrgentAlert.objects.filter(pk=alert.pk).update(zalo_status=status[:200])
    return status


@shared_task(ignore_result=True)
def watch_channels():
    """Beat job: raise "channel down" for every live channel that is not working (stopped,
    disconnected, or a personal account the sidecar has no session for)."""
    from common import cluster

    if not cluster.is_leader():
        return {"standby": 1}
    from apps.accounts.models import Tenant

    from . import health
    from .alerts import on_channel_down

    raised = 0
    for tenant in Tenant.objects.filter(is_active=True):
        for row in health.channel_rows(tenant, probe_sidecar=True):
            channel = row["_channel"]
            if row["down_reason"] == "never_connected" or (
                row["down_reason"] == "disconnected" and channel.connected_at is None
            ):
                continue  # never connected yet: that is setup, not an outage
            if row["down_reason"]:
                on_channel_down(channel, row["down_reason"])
                raised += 1
    return {"down": raised}
