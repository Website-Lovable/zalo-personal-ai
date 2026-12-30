"""Referrer pages (own data only, no e-mail / phone of the people referred) and the operator's
payout list."""

import csv

from django.conf import settings
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.openapi import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.rbac import IsTenantMember
from apps.billing import platform
from apps.billing.operator_views import csv_safe
from apps.billing.services import public_url
from common.api_input import int_param
from common.audit import client_ip, log_action

from . import services
from .models import Commission, PayeeProfile, Referral, ReferralCode


class ClickSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=20)


class PayeeSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayeeProfile
        fields = ["full_name", "tax_id", "bank_name", "bank_account", "account_holder", "declared"]
        extra_kwargs = {
            "tax_id": {"max_length": 20},
            "bank_account": {"max_length": 30},
        }


class ClickView(APIView):
    """A referral link was opened. Always "ok": the answer never says whether a code exists."""

    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "affiliate_click"

    @extend_schema(request=ClickSerializer, responses={200: OpenApiTypes.OBJECT})
    def post(self, request):
        data = ClickSerializer(data=request.data)
        if data.is_valid():
            services.record_click(data.validated_data["code"], client_ip(request))
        return Response({"ok": True})


class ProgramView(APIView):
    """The public terms, so the signup page knows whether to offer the code field."""

    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        return Response(_terms())


def _terms() -> dict:
    return {
        "enabled": platform.affiliate_enabled(),
        "rate_percent": settings.AFFILIATE_RATE_PERCENT,
        "window_months": settings.AFFILIATE_WINDOW_MONTHS,
        "hold_days": settings.AFFILIATE_HOLD_DAYS,
        "payout_day": settings.AFFILIATE_PAYOUT_DAY,
        "cookie_days": settings.AFFILIATE_COOKIE_DAYS,
    }


def _my_summary(request) -> dict:
    user = request.user
    mine = Commission.objects.filter(referrer=user, voided_at__isnull=True)
    money = mine.aggregate(
        pending=Sum("amount_vnd", filter=Q(paid_at__isnull=True)),
        paid=Sum("amount_vnd", filter=Q(paid_at__isnull=False)),
    )
    last = mine.filter(paid_at__isnull=False).order_by("-paid_at").first()
    upcoming = mine.filter(paid_at__isnull=True).order_by("payout_on").first()
    row = ReferralCode.objects.filter(user=user).first()
    return {
        **_terms(),
        "code": row.code if row else "",
        "link": public_url(f"/app/?ref={row.code}#/register", request) if row else "",
        "invited": Referral.objects.filter(referrer=user).count(),
        "bought": mine.values("tenant_id", "tenant_name").distinct().order_by().count(),
        "pending_vnd": money["pending"] or 0,
        "paid_vnd": money["paid"] or 0,
        "last_paid_at": last.paid_at.isoformat() if last else None,
        "next_payout_on": upcoming.payout_on.isoformat() if upcoming else None,
    }


class MyAffiliateView(APIView):
    """Every member has their own code. GET: my numbers. POST: give me a code."""

    permission_classes = [IsTenantMember]

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        return Response(_my_summary(request))

    @extend_schema(request=None, responses={200: OpenApiTypes.OBJECT})
    def post(self, request):
        if not platform.affiliate_enabled():
            raise ValidationError({"detail": "Chương trình giới thiệu chưa mở."})
        services.code_for(request.user)
        return Response(_my_summary(request))


class MyPayeeView(APIView):
    """Only ever the caller's own payout details."""

    permission_classes = [IsTenantMember]

    @extend_schema(responses={200: PayeeSerializer})
    def get(self, request):
        row = PayeeProfile.objects.filter(user=request.user).first()
        return Response(PayeeSerializer(row).data if row else {})

    @extend_schema(request=PayeeSerializer, responses={200: PayeeSerializer})
    def put(self, request):
        row = PayeeProfile.objects.filter(user=request.user).first()
        data = PayeeSerializer(row, data=request.data)
        data.is_valid(raise_exception=True)
        data.save(user=request.user)
        log_action("affiliate.payee_saved", user=request.user, request=request)
        return Response(data.data)


# --- Operator ------------------------------------------------------------------------------

STATUSES = ("due", "waiting", "paid", "void")


def _filtered(status: str):
    qs = Commission.objects.select_related("referrer__payee_profile")
    today = timezone.localdate()
    open_ = Q(paid_at__isnull=True, voided_at__isnull=True)
    if status == "due":
        return qs.filter(open_, payout_on__lte=today)
    if status == "waiting":
        return qs.filter(open_, payout_on__gt=today)
    if status == "paid":
        return qs.filter(paid_at__isnull=False).order_by("-paid_at")
    if status == "void":
        return qs.filter(voided_at__isnull=False).order_by("-voided_at")
    return qs


def _row(c: Commission) -> dict:
    user = c.referrer
    payee = getattr(user, "payee_profile", None) if user else None
    return {
        "id": c.pk,
        "status": services.status_of(c),
        "referrer": c.referrer_name,
        "referrer_email": user.email if user else "",
        "referrer_phone": user.phone if user else "",
        "customer": c.tenant_name,
        "base_vnd": c.base_vnd,
        "rate_percent": c.rate_percent,
        "amount_vnd": c.amount_vnd,
        "created_at": c.created_at.isoformat(),
        "due_at": c.due_at.isoformat(),
        "payout_on": c.payout_on.isoformat(),
        "paid_at": c.paid_at.isoformat() if c.paid_at else "",
        "void_reason": c.void_reason,
        "payable": not (c.paid_at or c.voided_at) and c.due_at <= timezone.now(),
        "payee": PayeeSerializer(payee).data if payee else None,
    }


class OperatorCommissionsView(APIView):
    permission_classes = [permissions.IsAdminUser]

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        status = request.query_params.get("status", "")
        if status and status not in STATUSES:
            raise ValidationError({"status": ["Trạng thái không hợp lệ."]})
        qs = _filtered(status)
        limit = int_param(request, "page_size", 50, low=1, high=200)
        offset = int_param(request, "offset", 0)
        totals = {s: _filtered(s).aggregate(v=Sum("amount_vnd"))["v"] or 0 for s in STATUSES}
        return Response(
            {
                "count": qs.count(),
                "totals": totals,
                "results": [_row(c) for c in qs[offset : offset + limit]],
            }
        )


class VoidSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500)


def _locked_open(pk: int) -> Commission:
    row = Commission.objects.select_for_update().filter(pk=pk).first()
    if row is None:
        raise NotFound("Không tìm thấy khoản hoa hồng.")
    if row.paid_at or row.voided_at:
        raise ValidationError({"detail": "Khoản này đã chi hoặc đã hủy."})
    return row


class OperatorCommissionPayView(APIView):
    """ "I have transferred it"."""

    permission_classes = [permissions.IsAdminUser]

    @extend_schema(request=None, responses={204: None})
    def post(self, request, pk: int):
        with transaction.atomic():
            row = _locked_open(pk)
            if row.due_at > timezone.now():
                raise ValidationError({"detail": "Chưa hết thời gian chờ hoàn tiền."})
            row.paid_at, row.paid_by = timezone.now(), request.user
            row.save(update_fields=["paid_at", "paid_by", "updated_at"])
            log_action(
                "affiliate.commission_paid",
                user=request.user,
                obj=row,
                changes={"amount_vnd": row.amount_vnd, "referrer": row.referrer_name},
                request=request,
            )
        return Response(status=204)


class OperatorCommissionVoidView(APIView):
    permission_classes = [permissions.IsAdminUser]

    @extend_schema(request=VoidSerializer, responses={204: None})
    def post(self, request, pk: int):
        data = VoidSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        with transaction.atomic():
            row = _locked_open(pk)
            row.voided_at, row.void_reason = timezone.now(), data.validated_data["reason"]
            row.save(update_fields=["voided_at", "void_reason", "updated_at"])
            log_action(
                "affiliate.commission_voided",
                user=request.user,
                obj=row,
                changes={"amount_vnd": row.amount_vnd, "reason": row.void_reason},
                request=request,
            )
        return Response(status=204)


class OperatorCommissionExportView(APIView):
    """CSV for the accountant, with the payout details."""

    permission_classes = [permissions.IsAdminUser]

    @extend_schema(responses={(200, "text/csv"): OpenApiTypes.BINARY})
    def get(self, request):
        status = request.query_params.get("status", "")
        columns = [
            "status", "referrer", "referrer_email", "referrer_phone", "customer", "base_vnd",
            "rate_percent", "amount_vnd", "payout_on", "paid_at", "void_reason",
        ]  # fmt: skip
        payee_columns = ["full_name", "tax_id", "bank_name", "bank_account", "account_holder"]
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="hoa-hong.csv"'
        response.write("\ufeff")
        out = csv.writer(response)
        out.writerow(columns + payee_columns)
        for commission in _filtered(status if status in STATUSES else ""):
            row = _row(commission)
            payee = row["payee"] or {}
            out.writerow(
                [csv_safe(row[c]) for c in columns]
                + [csv_safe(payee.get(c, "")) for c in payee_columns]
            )
        log_action("affiliate.payout_exported", user=request.user, request=request)
        return response
