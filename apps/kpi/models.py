"""KPI tracking settings per tenant (bộ não V4.4 mục 11-12).

KPIs only measure. Nothing here may change how the AI replies or stop the app: no other app
imports this module, and this module never touches the AI control / kill switch.
"""

from django.db import models

from common.models import DataOriginMixin, TimestampMixin


class KPISetting(TimestampMixin, DataOriginMixin):
    tenant = models.OneToOneField(
        "accounts.Tenant", on_delete=models.CASCADE, related_name="kpi_setting"
    )
    # "Theo dõi KPI" switch. Off by default (spec 12.2).
    enabled = models.BooleanField(default=False)
    # Tracking periods, so numbers are counted only while the switch was on:
    # [{"start": iso, "end": iso | null}, ...]. Kept when switched off: hidden, not deleted.
    periods = models.JSONField(default=list, blank=True)
    # Overrides of the provisional thresholds, {kpi_key: number}. Every change is audit-logged.
    thresholds = models.JSONField(default=dict, blank=True)
    # Thresholds stay "tạm" until the owner approves official ones (spec 12.6).
    thresholds_approved = models.BooleanField(default=False)
    # Pilot groups by channel: {"<channel_id>": "A" | "B"}. A = AI replies, B = a person replies.
    # Channels not listed count as group A.
    channel_groups = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = "Cài đặt KPI"
        verbose_name_plural = "Cài đặt KPI"

    def __str__(self):
        return f"KPI {self.tenant_id} {'on' if self.enabled else 'off'}"
