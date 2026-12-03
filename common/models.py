"""Shared base models: timestamps, data origin (demo|real), tenant scoping, audit log."""

from django.db import models


class TimestampMixin(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class DataOrigin(models.TextChoices):
    DEMO = "demo", "Demo"
    REAL = "real", "Real"


class DataOriginMixin(models.Model):
    """Every business record says whether it is demo (seed/sandbox) or real data."""

    data_origin = models.CharField(
        max_length=10, choices=DataOrigin.choices, default=DataOrigin.REAL, db_index=True
    )

    class Meta:
        abstract = True


class TenantQuerySet(models.QuerySet):
    def for_tenant(self, tenant):
        if tenant is None:
            return self.none()
        return self.filter(tenant=tenant)


class TenantScopedModel(TimestampMixin, DataOriginMixin):
    """Base for tenant-owned business records."""

    tenant = models.ForeignKey("accounts.Tenant", on_delete=models.CASCADE, related_name="+")

    objects = TenantQuerySet.as_manager()

    class Meta:
        abstract = True


class AuditLog(models.Model):
    """Audit trail of significant actions (Blueprint C2, Kickoff rule 7)."""

    tenant = models.ForeignKey(
        "accounts.Tenant", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    user = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    action = models.CharField(max_length=100, db_index=True)
    model_name = models.CharField(max_length=100, blank=True)
    object_id = models.CharField(max_length=64, blank=True)
    changes = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = TenantQuerySet.as_manager()

    class Meta:
        ordering = ["-timestamp"]
        indexes = [models.Index(fields=["tenant", "action"])]

    def __str__(self):
        return f"{self.timestamp:%Y-%m-%d %H:%M} {self.action} {self.model_name}#{self.object_id}"


class ClusterLease(models.Model):
    """A named, expiring lock shared by every machine that uses the same database.

    Two uses (``common/cluster.py``):
    - ``primary``: which machine is the active one when two machines run the app (hot
      standby, docs/VAN_HANH_2_MAY.md). Only the holder runs Celery, keeps the personal Zalo
      session and serves the Cloudflare tunnel.
    - ``once:<key>``: a one-time claim so the same send cannot run twice.

    Expiry is compared with the database clock, never a machine clock, so a PC whose clock is
    off cannot steal or keep the lease.
    """

    name = models.CharField(max_length=200, primary_key=True)
    holder = models.CharField(max_length=100, blank=True)
    acquired_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(db_index=True)

    def __str__(self):
        return f"{self.name} -> {self.holder or '-'}"
