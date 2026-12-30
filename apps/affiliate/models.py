"""Referral program: a user shares a code; what the referred organisation pays earns them a
commission, paid out by hand after the refund window."""

from django.conf import settings
from django.db import models

from common.fields import EncryptedTextField
from common.models import DataOriginMixin, TimestampMixin

USER = settings.AUTH_USER_MODEL


class ReferralCode(TimestampMixin, DataOriginMixin):
    """One per user, never changed: the link may already be out there."""

    user = models.OneToOneField(USER, on_delete=models.CASCADE, related_name="referral_code")
    code = models.CharField(max_length=7, unique=True)


class ReferralClick(TimestampMixin, DataOriginMixin):
    code = models.CharField(max_length=7, db_index=True)
    ip_hash = models.CharField(max_length=64, blank=True)


class Referral(TimestampMixin, DataOriginMixin):
    """``tenant`` signed up with ``referrer``'s code."""

    tenant = models.OneToOneField(
        "accounts.Tenant", on_delete=models.CASCADE, related_name="referral"
    )
    referrer = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    code = models.CharField(max_length=7)


class Commission(TimestampMixin, DataOriginMixin):
    """One per paid ledger line. Names are copied so the record survives deletions."""

    referrer = models.ForeignKey(USER, null=True, on_delete=models.SET_NULL, related_name="+")
    referrer_name = models.CharField(max_length=255)
    tenant = models.ForeignKey(
        "accounts.Tenant", null=True, on_delete=models.SET_NULL, related_name="+"
    )
    tenant_name = models.CharField(max_length=255)
    revenue = models.OneToOneField(
        "billing.RevenueEntry", on_delete=models.CASCADE, related_name="commission"
    )
    base_vnd = models.PositiveBigIntegerField()  # money received, VAT taken out
    rate_percent = models.PositiveSmallIntegerField()
    amount_vnd = models.PositiveBigIntegerField()
    due_at = models.DateTimeField()  # end of the refund window
    payout_on = models.DateField()  # scheduled payout date
    paid_at = models.DateTimeField(null=True, blank=True)
    paid_by = models.ForeignKey(
        USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    voided_at = models.DateTimeField(null=True, blank=True)
    void_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["payout_on", "id"]


class PayeeProfile(TimestampMixin, DataOriginMixin):
    """Where to send the money. The identity and account numbers are encrypted at rest."""

    user = models.OneToOneField(USER, on_delete=models.CASCADE, related_name="payee_profile")
    full_name = models.CharField(max_length=150)
    tax_id = EncryptedTextField()  # CCCD or tax code
    bank_name = models.CharField(max_length=100)
    bank_account = EncryptedTextField()
    account_holder = models.CharField(max_length=150)
    declared = models.BooleanField(default=False)  # the user's own tax declaration
