"""API for the "KPI và hiệu quả" settings page. Owner only (spec 12.7)."""

from datetime import date

from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.rbac import IsTenantMember, RolePermission
from common.tenancy import get_request_tenant

from . import services

WEEK_PARAM = OpenApiParameter("week", OpenApiTypes.DATE, description="Ngày bất kỳ trong tuần")


def _week(request) -> date | None:
    raw = request.query_params.get("week")
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValidationError({"week": ["Ngày không hợp lệ (YYYY-MM-DD)."]}) from None


class OwnerOnly:
    permission_classes = [IsTenantMember, RolePermission]
    read_role = "owner"
    write_role = "owner"


class KPIView(OwnerOnly, APIView):
    @extend_schema(tags=["kpi"], parameters=[WEEK_PARAM], responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        setting = services.get_setting(get_request_tenant(request))
        return Response(services.dashboard(setting, _week(request)))

    @extend_schema(tags=["kpi"], request=OpenApiTypes.OBJECT, responses={200: OpenApiTypes.OBJECT})
    def patch(self, request):
        """Body (all optional): enabled, thresholds {key: number}, thresholds_approved,
        channel_groups {channel_id: "A"|"B"}."""
        setting = services.get_setting(get_request_tenant(request))
        data = request.data
        try:
            if "thresholds" in data:
                if not isinstance(data["thresholds"], dict):
                    raise ValueError("Ngưỡng không hợp lệ.")
                services.set_thresholds(setting, data["thresholds"], request=request)
            if "thresholds_approved" in data:
                services.set_thresholds_approved(
                    setting, bool(data["thresholds_approved"]), request=request
                )
            if "channel_groups" in data:
                if not isinstance(data["channel_groups"], dict):
                    raise ValueError("Nhóm kênh không hợp lệ.")
                services.set_channel_groups(setting, data["channel_groups"], request=request)
            if "enabled" in data:
                services.set_enabled(setting, bool(data["enabled"]), request=request)
        except ValueError as e:
            raise ValidationError({"detail": str(e)}) from None
        return Response(services.dashboard(setting, _week(request)))


class KPIReportView(OwnerOnly, APIView):
    @extend_schema(tags=["kpi"], parameters=[WEEK_PARAM], responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        """Weekly report: the same aggregates for one week, ready to read or print."""
        tenant = get_request_tenant(request)
        setting = services.get_setting(tenant)
        if not setting.enabled:
            raise ValidationError({"detail": "Chưa bật Theo dõi KPI."})
        day = _week(request) or timezone.localdate()
        week = services.compute_week(setting, services.week_start(day))
        return Response(
            {
                "tenant": tenant.name,
                "generated_at": timezone.now().isoformat(),
                "thresholds_approved": setting.thresholds_approved,
                **week,
            }
        )
