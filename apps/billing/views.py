"""Billing API: status, checkout (redirect to OnePay), OnePay return + IPN, order history."""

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
from common.audit import client_ip
from common.limits import PAID_TIERS
from common.tenancy import get_request_tenant

from . import services
from .models import PaymentOrder
from .onepay import IPN_BAD, IPN_OK


class PaymentOrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentOrder
        fields = [
            "order_code",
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


class CheckoutSerializer(serializers.Serializer):
    tier = serializers.ChoiceField(choices=PAID_TIERS)
    months = serializers.IntegerField(default=1, min_value=1, max_value=36)


class BillingStatusView(APIView):
    """Whether this tenant can pay online, current paid period, month options."""

    permission_classes = [IsTenantMember]

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        tenant = get_request_tenant(request)
        available, reason = services.online_payment_available(tenant)
        info = services.billing_info(tenant)
        return Response(
            {
                "online_payment": available,
                "reason": reason,
                "sandbox": settings.ONEPAY_MODE != "live",
                "provider": "onepay",
                "month_options": list(settings.BILLING_MONTH_OPTIONS),
                "tier": tenant.subscription_tier,
                "paid_until": info.get("paid_until") if info.get("auto_expire") else None,
                "grace_days": settings.BILLING_GRACE_DAYS,
            }
        )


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
        try:
            order, url = services.create_checkout(
                tenant=get_request_tenant(request),
                user=request.user,
                tier=serializer.validated_data["tier"],
                months=serializer.validated_data["months"],
                client_ip=client_ip(request),
                request=request,
            )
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
