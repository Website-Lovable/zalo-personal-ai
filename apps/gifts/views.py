"""API lịch quà cho trang Nhóm Zalo + trang duyệt công khai bằng link gửi qua Zalo.

Trang duyệt không cần đăng nhập (chủ bấm từ Zalo trên điện thoại), nên nó chỉ nhận một token
không đoán được và chỉ hiện đúng 2 bài quà của tuần đó - không có dữ liệu khách hàng nào.
"""

from __future__ import annotations

from datetime import timedelta

from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.rbac import IsTenantMember, RolePermission
from apps.accounts.visibility import visible_to
from common.audit import log_action
from common.tenancy import get_request_tenant

from . import services
from .models import GiftPost, GiftProgram, GiftRequest
from .report import weekly_report_text
from .rotation import week_start
from .serializers import GiftPostSerializer, GiftProgramSerializer, GiftRequestSerializer


class GiftProgrammeView(APIView):
    """Lịch quà tuần này + tuần sau, lượt xin quà gần đây, và công tắc chung."""

    permission_classes = [IsTenantMember, RolePermission]
    write_role = "owner"
    serializer_class = GiftProgramSerializer

    @extend_schema(responses=GiftProgramSerializer)
    def get(self, request):
        tenant = get_request_tenant(request)
        this_week = week_start(timezone.localdate())
        next_week = this_week + timedelta(days=7)
        posts = GiftPost.objects.filter(
            tenant=tenant, week_start__in=[this_week, next_week]
        ).prefetch_related("items__gift")
        # Tên người xin quà và tên nhóm là dữ liệu khách: chỉ hiện của kênh được cấp.
        requests = visible_to(
            request.user, GiftRequest.objects.filter(tenant=tenant)
        ).select_related("group", "gift")[:20]
        return Response(
            {
                "program": GiftProgramSerializer(GiftProgram.for_tenant(tenant)).data,
                "this_week": GiftPostSerializer(
                    [p for p in posts if p.week_start == this_week], many=True
                ).data,
                "next_week": GiftPostSerializer(
                    [p for p in posts if p.week_start == next_week], many=True
                ).data,
                "requests": GiftRequestSerializer(requests, many=True).data,
                "report": weekly_report_text(tenant),
            }
        )

    @extend_schema(request=GiftProgramSerializer, responses=GiftProgramSerializer)
    def patch(self, request):
        """Bật/tắt công tắc chung của chương trình quà (chỉ chủ tài khoản)."""
        tenant = get_request_tenant(request)
        program = GiftProgram.for_tenant(tenant)
        serializer = GiftProgramSerializer(program, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        log_action(
            "gift_program.updated",
            tenant=tenant,
            obj=program,
            changes=dict(serializer.validated_data),
            request=request,
        )
        return Response(serializer.data)

    @extend_schema(request=None, responses=GiftPostSerializer(many=True))
    def post(self, request):
        """Soạn lịch tuần này ngay bây giờ (không chờ 15h thứ Hai) hoặc duyệt cả 3 bài."""
        tenant = get_request_tenant(request)
        week = week_start(timezone.localdate() + timedelta(days=7))
        action = str(request.data.get("action") or "plan")
        try:
            if action == "approve":
                posts = services.approve_week(tenant, week)
            else:
                posts = services.plan_week(tenant, week)
        except services.GiftFlowError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        log_action(f"gift_program.{action}", tenant=tenant, request=request)
        return Response(GiftPostSerializer(posts, many=True).data)


@csrf_exempt
@require_http_methods(["GET", "POST"])
def weekly_approval(request, token: str):
    """Trang chủ bấm từ Zalo để duyệt cả 2 bài quà của tuần sau bằng một lần bấm."""
    post = get_object_or_404(
        GiftPost.objects.select_related("tenant").prefetch_related("items__gift"),
        approval_token=token,
    )
    posts = list(
        GiftPost.objects.filter(tenant=post.tenant, week_start=post.week_start).prefetch_related(
            "items__gift"
        )
    )
    approved = False
    if request.method == "POST":
        services.approve_week(post.tenant, post.week_start, by_token=token)
        posts = list(
            GiftPost.objects.filter(
                tenant=post.tenant, week_start=post.week_start
            ).prefetch_related("items__gift")
        )
        approved = True
    return render(
        request,
        "gifts/approve.html",
        {
            "week_start": post.week_start,
            "posts": posts,
            "approved": approved or all(p.status != GiftPost.Status.DRAFT for p in posts),
        },
    )
