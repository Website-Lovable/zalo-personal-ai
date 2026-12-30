"""Plan purchases paid online through OnePay (payment history + order status)."""

from django.conf import settings
from django.db import models

from common.models import DataOriginMixin, TenantScopedModel, TimestampMixin


class PaymentOrder(TenantScopedModel):
    """One checkout attempt for a paid plan. Card data never touches us (OnePay hosts it)."""

    class Status(models.TextChoices):
        PENDING = "pending", "Chờ thanh toán"
        PAID = "paid", "Đã thanh toán"
        FAILED = "failed", "Không thành công"
        EXPIRED = "expired", "Hết hạn"

    class Provider(models.TextChoices):
        ONEPAY = "onepay", "OnePay"
        SEPAY = "sepay", "SePay (chuyển khoản ACB)"
        MANUAL = "manual", "Ghi nhận tay"

    order_code = models.CharField(max_length=40, unique=True)  # vpc_MerchTxnRef / SePay content
    provider = models.CharField(max_length=20, choices=Provider.choices, default=Provider.ONEPAY)
    sandbox = models.BooleanField(default=True)
    tier = models.CharField(max_length=20)
    months = models.PositiveSmallIntegerField(default=1)
    amount_vnd = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3, default="VND")
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    client_ip = models.GenericIPAddressField(null=True, blank=True)
    # OnePay's answer
    response_code = models.CharField(max_length=10, blank=True)
    response_message = models.CharField(max_length=255, blank=True)
    provider_txn_no = models.CharField(max_length=40, blank=True)  # vpc_TransactionNo
    confirmed_via = models.CharField(max_length=10, blank=True)  # return|ipn|sepay_wh|manual
    # SePay's own transaction id (its "id" field), for dedup across repeat webhook deliveries.
    sepay_txn_id = models.CharField(max_length=40, null=True, blank=True, unique=True)
    raw_response = models.JSONField(default=dict, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    # Plan period bought by this order (set when paid)
    period_start = models.DateTimeField(null=True, blank=True)
    period_end = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "status"])]

    def __str__(self):
        return f"{self.order_code} {self.tier} {self.amount_vnd} {self.status}"


class TrialClaim(TimestampMixin, DataOriginMixin):
    """ "This e-mail / phone has had its free trial". Deliberately NOT tied to a tenant or user:
    it must outlive a deleted account, otherwise delete-and-register-again is a new trial.
    Only a keyed hash is kept, never the address or number itself."""

    class Kind(models.TextChoices):
        EMAIL = "email", "Email"
        PHONE = "phone", "Số điện thoại"

    kind = models.CharField(max_length=5, choices=Kind.choices)
    digest = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["kind", "digest"], name="billing_trialclaim_once")
        ]


class RevenueEntry(TimestampMixin, DataOriginMixin):
    """The revenue ledger: one line per money received or plan given away.

    Kept when the tenant is deleted (accounting needs it), hence SET_NULL plus a name copy.
    Only the operator reads it. A gift is always 0 đồng, so it can never inflate revenue."""

    class Kind(models.TextChoices):
        NEW = "new", "Mua mới"
        RENEW = "renew", "Gia hạn"
        CHANGE = "change", "Đổi gói"
        GIFT = "gift", "Tặng"

    class Method(models.TextChoices):
        ONEPAY = "onepay", "OnePay"
        SEPAY = "sepay", "SePay"
        MANUAL = "manual", "Xác nhận tay"
        GIFT = "gift", "Tặng"

    tenant = models.ForeignKey(
        "accounts.Tenant", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    tenant_name = models.CharField(max_length=255)
    kind = models.CharField(max_length=6, choices=Kind.choices)
    method = models.CharField(max_length=6, choices=Method.choices)
    tier = models.CharField(max_length=20)
    months = models.PositiveSmallIntegerField(default=0)
    amount_vnd = models.PositiveBigIntegerField(default=0)
    order = models.OneToOneField(
        PaymentOrder, null=True, blank=True, on_delete=models.SET_NULL, related_name="revenue"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    note = models.CharField(max_length=500, blank=True)
    sandbox = models.BooleanField(default=False)
    period_start = models.DateTimeField(null=True, blank=True)
    period_end = models.DateTimeField(null=True, blank=True)
    refunded_at = models.DateTimeField(null=True, blank=True)  # money given back
    refund_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(kind="gift") | models.Q(amount_vnd=0),
                name="billing_gift_is_free",
            )
        ]


class PlanGrant(TimestampMixin, DataOriginMixin):
    """A plan the operator gave free (big-customer trial, goodwill): who, why, until when, and
    how it ended."""

    class EndReason(models.TextChoices):
        EXPIRED = "expired", "Hết hạn"
        REVOKED = "revoked", "Thu hồi"
        BOUGHT = "bought", "Khách đã mua"
        REPLACED = "replaced", "Đổi gói khác"

    tenant = models.ForeignKey(
        "accounts.Tenant", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    tenant_name = models.CharField(max_length=255)
    tier = models.CharField(max_length=20)
    ends_at = models.DateTimeField(null=True, blank=True)  # None = no end date
    reason = models.CharField(max_length=500)
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    extensions = models.PositiveSmallIntegerField(default=0)
    ended_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(max_length=8, choices=EndReason.choices, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant"],
                condition=models.Q(ended_at__isnull=True),
                name="billing_one_open_grant",
            )
        ]


class PlanConfig(TimestampMixin):
    """What the operator changed about one plan in "Bảng giá". Only values that differ from the
    defaults in common.limits are stored, so an untouched plan keeps following the code/.env."""

    tier = models.CharField(max_length=20, unique=True)
    values = models.JSONField(default=dict, blank=True)


class PlatformSetting(TimestampMixin):
    """What the platform operator changes without a deploy. A single row (pk=1)."""

    trial_days = models.PositiveSmallIntegerField(null=True, blank=True)  # None = .env value
    affiliate_enabled = models.BooleanField(default=False)  # off until the owner turns it on
    # How long the free Base plan may be used (see free_period.py). None = no limit.
    free_days = models.PositiveSmallIntegerField(null=True, blank=True)
    free_since = models.DateTimeField(null=True, blank=True)  # when the limit was switched on
    # Set only when the operator chose to apply it to accounts older than ``free_since`` too;
    # their free days are counted from this moment, so nobody is cut off on the spot.
    free_existing_since = models.DateTimeField(null=True, blank=True)

    @classmethod
    def load(cls) -> "PlatformSetting":
        return cls.objects.filter(pk=1).first() or cls(pk=1)

    @property
    def effective_trial_days(self) -> int:
        return settings.SIGNUP_TRIAL_DAYS if self.trial_days is None else self.trial_days
