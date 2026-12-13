"""System health records and urgent alerts (V6.0 phase 4)."""

from django.db import models

from common.models import TenantScopedModel


class SystemHeartbeat(models.Model):
    """Last report of a platform job that runs outside Django (database backup, deploy).

    Not tenant data: one row per job name, written by ``manage.py ops_beat`` or directly by
    the backup container (deploy/scripts/backup_loop.sh) with psql.
    """

    name = models.CharField(max_length=50, unique=True)
    at = models.DateTimeField()
    ok = models.BooleanField(default=True)
    detail = models.JSONField(default=dict, blank=True)

    def __str__(self):
        return f"{self.name} @ {self.at:%Y-%m-%d %H:%M} ({'ok' if self.ok else 'fail'})"


class AlertSettings(TenantScopedModel):
    """Where and when the owner gets urgent alerts on Zalo. The browser notification is
    switched on in the browser itself (it needs the user's permission there)."""

    # Sending account (a channel of this tenant) and the owner's Zalo id as that account
    # sees it. Empty = use the CRS lead-notice target of this tenant, if any.
    notify_channel = models.ForeignKey(
        "zalo_channels.Channel", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    notify_zalo_user_id = models.CharField(max_length=100, blank=True)
    zalo_enabled = models.BooleanField(default=True)
    on_human_needed = models.BooleanField(default=True)
    on_channel_down = models.BooleanField(default=True)
    on_hot_lead = models.BooleanField(default=True)
    # At most this many Zalo alerts per 24 hours (the browser still gets every alert).
    daily_zalo_cap = models.PositiveSmallIntegerField(default=20)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant"], name="uniq_alert_settings")]

    @classmethod
    def for_tenant(cls, tenant):
        obj, _ = cls.objects.get_or_create(tenant=tenant)
        return obj


class UrgentAlert(TenantScopedModel):
    """One urgent alert raised for a tenant (history + de-duplication)."""

    class Kind(models.TextChoices):
        HUMAN_NEEDED = "human_needed", "Khách cần người"
        CHANNEL_DOWN = "channel_down", "Kênh Zalo ngừng hoạt động"
        HOT_LEAD = "hot_lead", "Khách tiềm năng nóng"

    kind = models.CharField(max_length=20, choices=Kind.choices, db_index=True)
    # Same key within the repeat window = same alert (not sent twice).
    key = models.CharField(max_length=100, db_index=True)
    title = models.CharField(max_length=200)
    body = models.CharField(max_length=500, blank=True)
    href = models.CharField(max_length=200, blank=True)  # admin UI route, e.g. #/work
    zalo_status = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["tenant", "key", "created_at"])]

    def __str__(self):
        return f"{self.kind} {self.key}"
