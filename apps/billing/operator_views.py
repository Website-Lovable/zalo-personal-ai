"""Platform operator (Django staff) actions on money and plans: revenue ledger, manual
payment confirmation, gifted plans."""

import csv
from datetime import datetime, time

from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.openapi import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Tenant
from common.api_input import int_param
from common.audit import log_action
from common.limits import PAID_TIERS

from . import grants, ledger, services
from .models import PlanGrant, PlatformSetting, RevenueEntry


class GrantSerializer(serializers.Serializer):
    tier = serializers.ChoiceField(choices=PAID_TIERS)
    ends_on = serializers.DateField(required=False, allow_null=True)  # None = no end date
    reason = serializers.CharField(max_length=500)


class ConfirmSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=500)
    amount_vnd = serializers.IntegerField(min_value=1, max_value=10**12, required=False)


class ManualPaymentSerializer(ConfirmSerializer):
    tier = serializers.ChoiceField(choices=PAID_TIERS)
    months = serializers.IntegerField(min_value=1, max_value=36)
    amount_vnd = serializers.IntegerField(min_value=1, max_value=10**12)


def _tenant(pk: int) -> Tenant:
    tenant = Tenant.objects.filter(pk=pk).first()
    if tenant is None:
        raise NotFound("Không tìm thấy tenant.")
    return tenant


def _grant_row(grant: PlanGrant) -> dict:
    return {
        "tier": grant.tier,
        "ends_at": grant.ends_at.isoformat() if grant.ends_at else None,
        "reason": grant.reason,
        "granted_by": grant.granted_by.username if grant.granted_by else "",
        "extensions": grant.extensions,
        "created_at": grant.created_at.isoformat(),
        "ended_at": grant.ended_at.isoformat() if grant.ended_at else None,
        "end_reason": grant.get_end_reason_display() if grant.end_reason else "",
    }


class OperatorGrantView(APIView):
    """GET: gift history of one tenant. POST: give / extend a plan. DELETE: take it back."""

    permission_classes = [permissions.IsAdminUser]

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request, pk: int):
        rows = PlanGrant.objects.filter(tenant=_tenant(pk)).select_related("granted_by")[:50]
        return Response({"results": [_grant_row(g) for g in rows]})

    @extend_schema(request=GrantSerializer, responses={201: OpenApiTypes.OBJECT})
    def post(self, request, pk: int):
        data = GrantSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        day = data.validated_data.get("ends_on")
        # "Until 31/12" means until the end of that day, local time.
        ends_at = timezone.make_aware(datetime.combine(day, time(23, 59, 59))) if day else None
        try:
            given = grants.grant(
                _tenant(pk).pk,
                tier=data.validated_data["tier"],
                ends_at=ends_at,
                reason=data.validated_data["reason"],
                actor=request.user,
                request=request,
            )
        except grants.GrantError as exc:
            raise ValidationError({"detail": str(exc)}) from None
        return Response(_grant_row(given), status=201)

    @extend_schema(request=None, responses={204: None})
    def delete(self, request, pk: int):
        try:
            grants.revoke(_tenant(pk).pk, actor=request.user, request=request)
        except grants.GrantError as exc:
            raise ValidationError({"detail": str(exc)}) from None
        return Response(status=204)


class OperatorManualPaymentView(APIView):
    """Record money received outside any checkout and switch the plan on."""

    permission_classes = [permissions.IsAdminUser]

    @extend_schema(request=ManualPaymentSerializer, responses={201: OpenApiTypes.OBJECT})
    def post(self, request, pk: int):
        data = ManualPaymentSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            order = services.record_manual_payment(
                _tenant(pk), actor=request.user, request=request, **data.validated_data
            )
        except services.CheckoutError as exc:
            raise ValidationError({"detail": str(exc)}) from None
        return Response(
            {"order_code": order.order_code, "period_end": order.period_end}, status=201
        )


class OperatorConfirmPaymentView(APIView):
    """ "I have seen the money": mark a waiting / failed order paid."""

    permission_classes = [permissions.IsAdminUser]

    @extend_schema(request=ConfirmSerializer, responses={200: OpenApiTypes.OBJECT})
    def post(self, request, order_code: str):
        data = ConfirmSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            order = services.confirm_manually(
                order_code, actor=request.user, request=request, **data.validated_data
            )
        except services.CheckoutError as exc:
            raise ValidationError({"detail": str(exc)}) from None
        return Response({"order_code": order.order_code, "period_end": order.period_end})


def _revenue_queryset():
    return RevenueEntry.objects.select_related("actor", "order")


def _revenue_row(e: RevenueEntry) -> dict:
    return {
        "id": e.pk,
        "at": e.created_at.isoformat(),
        "tenant_id": e.tenant_id,
        "tenant_name": e.tenant_name,
        "kind": e.kind,
        "kind_label": e.get_kind_display(),
        "method": e.get_method_display(),
        "tier": e.tier,
        "months": e.months,
        "amount_vnd": e.amount_vnd,
        "order_code": e.order.order_code if e.order else "",
        "actor": e.actor.username if e.actor else "",
        "note": e.note,
        "sandbox": e.sandbox,
        "refunded_at": e.refunded_at.isoformat() if e.refunded_at else "",
        "refund_reason": e.refund_reason,
    }


class OperatorRevenueView(APIView):
    """The revenue ledger. Totals count real money only (no sandbox; gifts are 0 đồng)."""

    permission_classes = [permissions.IsAdminUser]

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        limit = int_param(request, "page_size", 50, low=1, high=200)
        offset = int_param(request, "offset", 0)
        qs = _revenue_queryset()
        summary = RevenueEntry.objects.aggregate(
            total_vnd=Sum(
                "amount_vnd",
                filter=Q(sandbox=False, data_origin="real", refunded_at__isnull=True),
            ),
            paid=Count("id", filter=~Q(kind="gift")),
            gifts=Count("id", filter=Q(kind="gift")),
        )
        summary["total_vnd"] = summary["total_vnd"] or 0
        return Response(
            {
                "count": qs.count(),
                "summary": summary,
                "results": [_revenue_row(e) for e in qs[offset : offset + limit]],
            }
        )


CSV_COLUMNS = (
    "at",
    "tenant_name",
    "kind_label",
    "tier",
    "months",
    "amount_vnd",
    "method",
    "order_code",
    "actor",
    "note",
    "sandbox",
    "refunded_at",
    "refund_reason",
)


def csv_safe(value):
    """A cell starting with = + - @ is a formula to Excel: names and notes are typed by people."""
    text = str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


class OperatorRevenueExportView(APIView):
    """The whole ledger as CSV for the accountant."""

    permission_classes = [permissions.IsAdminUser]

    @extend_schema(responses={(200, "text/csv"): OpenApiTypes.BINARY})
    def get(self, request):
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="so-doanh-thu.csv"'
        response.write("\ufeff")  # Excel needs the BOM to read Vietnamese
        out = csv.writer(response)
        out.writerow(CSV_COLUMNS)
        for entry in _revenue_queryset().iterator():
            row = _revenue_row(entry)
            out.writerow([csv_safe(row[c]) for c in CSV_COLUMNS])
        return response


class PlatformSettingSerializer(serializers.Serializer):
    trial_days = serializers.IntegerField(min_value=0, max_value=365, required=False)
    affiliate_enabled = serializers.BooleanField(required=False)


def _platform_row(row: PlatformSetting) -> dict:
    return {"trial_days": row.effective_trial_days, "affiliate_enabled": row.affiliate_enabled}


class OperatorSettingsView(APIView):
    """Trial length and the affiliate switch."""

    permission_classes = [permissions.IsAdminUser]

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        return Response(_platform_row(PlatformSetting.load()))

    @extend_schema(request=PlatformSettingSerializer, responses={200: OpenApiTypes.OBJECT})
    def patch(self, request):
        data = PlatformSettingSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        row = PlatformSetting.load()
        before = _platform_row(row)
        for key, value in data.validated_data.items():
            setattr(row, key, value)
        row.save()
        log_action(
            "operator.platform_settings_changed",
            user=request.user,
            changes={"from": before, "to": _platform_row(row)},
            request=request,
        )
        return Response(_platform_row(row))


class RefundSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500)


class OperatorRefundView(APIView):
    """Record that a payment was given back."""

    permission_classes = [permissions.IsAdminUser]

    @extend_schema(request=RefundSerializer, responses={204: None})
    def post(self, request, pk: int):
        data = RefundSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            ledger.refund(pk, actor=request.user, request=request, **data.validated_data)
        except ledger.RefundError as exc:
            raise ValidationError({"detail": str(exc)}) from None
        return Response(status=204)
