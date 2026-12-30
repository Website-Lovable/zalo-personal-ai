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
    confirmed_via = models.CharField(max_length=10, blank=True)  # return | ipn | sepay_wh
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
