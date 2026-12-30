"""Billing API: status, checkout (OnePay redirect or SePay bank transfer), settlement (OnePay
return/IPN, SePay webhook), order history."""

import json
import logging

from django.conf import settings
from django.http import HttpResponse, HttpResponseRedirect
from drf_spectacular.openapi import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.rbac import IsTenantMember, RolePermission
from common.api_input import int_param
from common.audit import client_ip
from common.limits import PAID_TIERS
from common.tenancy import get_request_tenant

from . import free_period, services, trial
from . import sepay as sepay_gateway
from . import usage as ai_usage
from .models import PaymentOrder
from .onepay import IPN_BAD, IPN_OK

logger = logging.getLogger(__name__)


class PaymentOrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentOrder
        fields = [
            "order_code",
            "provider",
            "tier",
            "months",
            "amount_vnd",
            "currency",
            "status",
            "sandbox",
            "response_code",
            "response_message",
            "provider_txn_no",
            "paid_at",
            "period_start",
            "period_end",
            "created_at",
        ]
        read_only_fields = fields


class OperatorPaymentOrderSerializer(PaymentOrderSerializer):
    """Orders of every tenant for the Operator Console. No card data exists to show:
    OnePay hosts the card form, we only keep its answer. ``raw_response`` stays out."""

    tenant_id = serializers.IntegerField(read_only=True)
    tenant_name = serializers.CharField(source="tenant.name", read_only=True)
    tenant_slug = serializers.CharField(source="tenant.slug", read_only=True)
    created_by = serializers.CharField(source="created_by.username", read_only=True, default="")

    class Meta(PaymentOrderSerializer.Meta):
        fields = [
            *PaymentOrderSerializer.Meta.fields,
            "tenant_id",
            "tenant_name",
            "tenant_slug",
            "created_by",
            "confirmed_via",
        ]
        read_only_fields = fields


class CheckoutSerializer(serializers.Serializer):
    tier = serializers.ChoiceField(choices=PAID_TIERS)
    months = serializers.IntegerField(default=1, min_value=1, max_value=36)
    provider = serializers.ChoiceField(
        # A customer can only pay through a gateway; "manual" is the operator's own record.
        choices=[PaymentOrder.Provider.ONEPAY, PaymentOrder.Provider.SEPAY],
        default=PaymentOrder.Provider.ONEPAY,
    )


def _gift_state(tenant, info: dict) -> dict:
    active = bool(info.get("gift") and info.get("plan") == tenant.subscription_tier)
    return {"active": active, "ends_at": info.get("paid_until") if active else None}


class BillingStatusView(APIView):
    """Whether this tenant can pay online, current paid period, month options."""

    permission_classes = [IsTenantMember]

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        tenant = get_request_tenant(request)
        available, reason = services.online_payment_available(tenant)
        sepay_available, sepay_reason = services.sepay_available(tenant)
        info = services.billing_info(tenant)
        return Response(
            {
                "online_payment": available,
                "reason": reason,
                "sandbox": settings.ONEPAY_MODE != "live",
                "provider": "onepay",
                "sepay_online_payment": sepay_available,
                "sepay_reason": sepay_reason,
                "month_options": list(settings.BILLING_MONTH_OPTIONS),
                "tier": tenant.subscription_tier,
                "paid_until": info.get("paid_until")
                if info.get("auto_expire") and not info.get("trial")
                else None,
                "grace_days": settings.BILLING_GRACE_DAYS,
                "trial": trial.state(tenant),
                "free_period": free_period.state(tenant),
                "offers": services.offers(tenant),
                "gift": _gift_state(tenant, info),
                "ai_turns": ai_usage.state(tenant),
            }
        )


class StartTrialView(APIView):
    """Owner starts the free trial (once per tenant, only from the free plan)."""

    permission_classes = [IsTenantMember, RolePermission]
    read_role = "owner"
    write_role = "owner"

    @extend_schema(request=None, responses={200: OpenApiTypes.OBJECT})
    def post(self, request):
        try:
            tenant = trial.start(get_request_tenant(request), user=request.user, request=request)
        except trial.TrialNotAvailable as exc:
            raise ValidationError({"detail": str(exc)}) from None
        return Response(trial.state(tenant))


class CheckoutView(APIView):
    """Owner starts paying for a plan: creates the order, returns the OnePay URL."""

    permission_classes = [IsTenantMember, RolePermission]
    read_role = "owner"
    write_role = "owner"
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "billing_checkout"

    @extend_schema(request=CheckoutSerializer, responses={201: OpenApiTypes.OBJECT})
    def post(self, request):
        serializer = CheckoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant = get_request_tenant(request)
        kwargs = dict(
            tenant=tenant,
            user=request.user,
            tier=serializer.validated_data["tier"],
            months=serializer.validated_data["months"],
            client_ip=client_ip(request),
            request=request,
        )
        try:
            if serializer.validated_data["provider"] == "sepay":
                order, bank_transfer = services.create_sepay_checkout(**kwargs)
                return Response(
                    {
                        "order": PaymentOrderSerializer(order).data,
                        "redirect_url": None,
                        "bank_transfer": bank_transfer,
                    },
                    status=201,
                )
            order, url = services.create_checkout(**kwargs)
        except services.CheckoutError as exc:
            raise ValidationError({"detail": str(exc)}) from None
        return Response(
            {"order": PaymentOrderSerializer(order).data, "redirect_url": url}, status=201
        )


class OrderListView(APIView):
    """Payment history of the caller's tenant (owner / admin)."""

    permission_classes = [IsTenantMember, RolePermission]
    read_role = "admin"

    @extend_schema(responses={200: PaymentOrderSerializer(many=True)})
    def get(self, request):
        qs = PaymentOrder.objects.for_tenant(get_request_tenant(request))[:100]
        return Response({"results": PaymentOrderSerializer(qs, many=True).data})


class OrderDetailView(APIView):
    permission_classes = [IsTenantMember, RolePermission]
    read_role = "admin"

    @extend_schema(responses={200: PaymentOrderSerializer})
    def get(self, request, order_code):
        order = (
            PaymentOrder.objects.for_tenant(get_request_tenant(request))
            .filter(order_code=order_code)
            .first()
        )
        if order is None:
            raise NotFound()
        return Response(PaymentOrderSerializer(order).data)


class OnePayReturnView(APIView):
    """OnePay sends the buyer's browser here. Settle, then show the result page in the app."""

    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []

    @extend_schema(exclude=True)
    def get(self, request):
        ok, order = services.settle(request.query_params.dict(), via="return")
        if not ok or order is None:
            return HttpResponseRedirect(services.public_url("/app/#/billing/result/invalid"))
        return HttpResponseRedirect(
            services.public_url(f"/app/#/billing/result/{order.order_code}")
        )


class OnePayIPNView(APIView):
    """OnePay server-to-server confirmation. Plain-text answer is part of OnePay's contract."""

    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []

    @extend_schema(exclude=True)
    def get(self, request):
        ok, _order = services.settle(request.query_params.dict(), via="ipn")
        return HttpResponse(IPN_OK if ok else IPN_BAD, content_type="text/plain")

    @extend_schema(exclude=True)
    def post(self, request):
        data = request.query_params.dict()
        data.update({k: v for k, v in request.POST.items()})
        ok, _order = services.settle(data, via="ipn")
        return HttpResponse(IPN_OK if ok else IPN_BAD, content_type="text/plain")


class SePayWebhookView(APIView):
    """SePay's server-to-server notification when a transfer lands in our ACB account.

    HMAC-SHA256 signed (see apps.billing.sepay.verify_signature); unlike OnePay's IPN this
    has no shared query-string contract, so the body is read and verified as raw bytes before
    any DRF parsing touches it. Per SePay's contract we must answer exactly
    ``{"success": true}`` within 30s for every request that really came from SePay, whether or
    not it matched one of our orders -- otherwise SePay keeps retrying it forever.
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []

    @extend_schema(exclude=True)
    def post(self, request):
        try:
            cfg = sepay_gateway.SePayConfig.from_settings()
        except sepay_gateway.SePayConfigError:
            logger.error("SePay webhook received but SePay is misconfigured")
            return Response(status=503)
        raw_body = request.body
        signature = request.META.get("HTTP_X_SEPAY_SIGNATURE", "")
        timestamp = request.META.get("HTTP_X_SEPAY_TIMESTAMP", "")
        if not sepay_gateway.verify_signature(raw_body, timestamp, signature, cfg.webhook_secret):
            logger.warning("SePay webhook with a missing/invalid signature")
            return Response(status=401)
        try:
            payload = json.loads(raw_body.decode("utf-8") or "{}")
        except ValueError:
            return Response(status=400)
        services.settle_sepay(payload if isinstance(payload, dict) else {})
        return Response({"success": True})


class OperatorPaymentsView(APIView):
    """Operator console: read-only list of payment orders of all tenants (staff only)."""

    permission_classes = [permissions.IsAdminUser]

    @extend_schema(responses={200: OperatorPaymentOrderSerializer(many=True)})
    def get(self, request):
        from django.db.models import Count, Q, Sum

        qs = PaymentOrder.objects.select_related("tenant", "created_by").order_by("-created_at")
        status = request.query_params.get("status", "")
        if status:
            if status not in PaymentOrder.Status.values:
                raise ValidationError({"status": ["Trạng thái không hợp lệ."]})
            qs = qs.filter(status=status)
        q = request.query_params.get("q", "").strip()[:100]
        if q:
            qs = qs.filter(
                Q(order_code__icontains=q)
                | Q(provider_txn_no__icontains=q)
                | Q(tenant__name__icontains=q)
                | Q(tenant__slug__icontains=q)
            )
        limit = int_param(request, "page_size", 50, low=1, high=200)
        offset = int_param(request, "offset", 0)
        summary = PaymentOrder.objects.aggregate(
            total=Count("id"),
            paid=Count("id", filter=Q(status="paid")),
            pending=Count("id", filter=Q(status="pending")),
            paid_live_vnd=Sum("amount_vnd", filter=Q(status="paid", sandbox=False)),
        )
        summary["paid_live_vnd"] = summary["paid_live_vnd"] or 0
        return Response(
            {
                "count": qs.count(),
                "summary": summary,
                "results": OperatorPaymentOrderSerializer(
                    qs[offset : offset + limit], many=True
                ).data,
            }
        )
