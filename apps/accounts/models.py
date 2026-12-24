import uuid

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone

from common.models import TimestampMixin


class Tenant(TimestampMixin):
    """One tenant = one account owner using the service (Blueprint C2)."""

    class Tier(models.TextChoices):
        BASIC = "basic", "Basic"
        PRO = "pro", "Pro"
        ENTERPRISE = "enterprise", "Enterprise"

    name = models.CharField(max_length=255)
    slug = models.SlugField(unique=True)
    subscription_tier = models.CharField(max_length=20, choices=Tier.choices, default=Tier.BASIC)
    is_active = models.BooleanField(default=True)
    settings = models.JSONField(default=dict, blank=True)
    # Mapping to the tenant id on the AIVA / CRS side (Kickoff 2.1).
    external_ref = models.CharField(max_length=100, blank=True, db_index=True)

    def __str__(self):
        return self.name


class User(AbstractUser):
    class Role(models.TextChoices):
        OWNER = "owner", "Chủ tài khoản"
        ADMIN = "admin", "Quản trị"
        TEAM_LEAD = "team_lead", "Trưởng nhóm"
        STAFF = "staff", "Nhân viên"
        VIEWER = "viewer", "Chỉ xem"

    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, null=True, blank=True, related_name="users"
    )
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.VIEWER)
    phone = models.CharField(max_length=20, blank=True)
    # Staff id in CRS. Approvals whose owner_staff_ref matches belong to this user.
    staff_ref = models.CharField(max_length=100, blank=True, db_index=True)

    def has_role(self, minimum: str) -> bool:
        from .rbac import role_at_least

        return role_at_least(self.role, minimum)


class ChannelMember(TimestampMixin):
    """Controls which channels a staff/team_lead user can access."""

    channel = models.ForeignKey(
        "zalo_channels.Channel", on_delete=models.CASCADE, related_name="members"
    )
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="channel_memberships")

    class Meta:
        unique_together = [("channel", "user")]
        ordering = ["id"]


class StaffInvite(TimestampMixin):
    """Single-use invite token; expires in 7 days. Created by admin/owner."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="invites")
    email = models.EmailField(blank=True)
    role = models.CharField(max_length=10, choices=User.Role.choices, default=User.Role.STAFF)
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    invited_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="sent_invites"
    )

    def is_valid(self) -> bool:
        return self.used_at is None and self.expires_at > timezone.now()


def staff_name_map(tenant) -> dict[str, str]:
    """``staff_ref`` -> a person's name, for every user of ``tenant`` that carries one.

    Takes a tenant or its id, and costs one query for a whole list, so serializing a page
    of rows stays flat.
    """
    rows = User.objects.filter(tenant_id=getattr(tenant, "pk", tenant)).exclude(staff_ref="")
    return {
        u.staff_ref: (u.get_full_name() or u.username).strip() or u.staff_ref
        for u in rows.only("staff_ref", "first_name", "last_name", "username")
    }
