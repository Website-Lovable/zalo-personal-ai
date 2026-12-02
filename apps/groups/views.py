"""REST API for Nhóm Zalo: enable/disable a group, review and send reply drafts.

Mounted at ``/api/groups/`` and ``/api/group-drafts/`` (see ``config/urls.py``). Enabling a
group is the owner's written risk acknowledgement that it will be read and answered by the
assistant (CLAUDE.md rule 2); sending a draft is the human approval step (rule 3).
"""

from __future__ import annotations

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.accounts.rbac import IsTenantMember, RolePermission
from common.audit import log_action
from common.tenancy import get_request_tenant

from . import services
from .models import GroupMessage, GroupReplyDraft, GroupStatus, ZaloGroup
from .serializers import GroupMessageSerializer, GroupReplyDraftSerializer, ZaloGroupSerializer


class SendDraftRequestSerializer(serializers.Serializer):
    text = serializers.CharField(allow_blank=False)


class ZaloGroupViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Danh sách nhóm Zalo và công tắc bật/tắt (rule 2: tenant phải xác nhận rủi ro).

    Groups are created only from the sidecar webhook (``services.get_or_create_group``), never
    through this API.
    """

    serializer_class = ZaloGroupSerializer
    permission_classes = [IsTenantMember, RolePermission]
    queryset = ZaloGroup.objects.select_related("channel")
    filterset_fields = ["status", "channel", "data_origin"]
    action_roles = {"enable": "owner", "disable": "owner"}

    def get_queryset(self):
        return super().get_queryset().filter(tenant=get_request_tenant(self.request))

    def _audit(self, verb: str, group: ZaloGroup) -> None:
        log_action(f"zalo_group.{verb}", tenant=group.tenant, obj=group, request=self.request)

    @extend_schema(request=None, responses=ZaloGroupSerializer)
    @action(detail=True, methods=["post"])
    def enable(self, request, pk=None):
        """Bật trợ lý cho nhóm này. Số nhóm đang chạy bị giới hạn theo gói dịch vụ."""
        group = self.get_object()
        tenant = get_request_tenant(self.request)
        limit = services.max_active_groups(tenant)
        active_count = ZaloGroup.objects.filter(tenant=tenant, status=GroupStatus.ACTIVE).count()
        if limit is not None and group.status != GroupStatus.ACTIVE and active_count >= limit:
            raise ValidationError(
                {
                    "detail": (
                        f"Gói {tenant.subscription_tier} chỉ cho phép chạy tối đa {limit} nhóm "
                        "cùng lúc. Hãy tắt một nhóm khác hoặc nâng cấp gói."
                    )
                }
            )
        group.status = GroupStatus.ACTIVE
        group.enabled_by = request.user
        group.enabled_at = timezone.now()
        group.save(update_fields=["status", "enabled_by", "enabled_at", "updated_at"])
        services.sync_allowlist(group.channel)
        self._audit("enabled", group)
        return Response(self.get_serializer(group).data)

    @extend_schema(request=None, responses=ZaloGroupSerializer)
    @action(detail=True, methods=["post"])
    def disable(self, request, pk=None):
        """Tạm dừng trợ lý cho nhóm này. Có thể bật lại sau."""
        group = self.get_object()
        group.status = GroupStatus.PAUSED
        group.save(update_fields=["status", "updated_at"])
        services.sync_allowlist(group.channel)
        self._audit("disabled", group)
        return Response(self.get_serializer(group).data)

    @action(detail=True, methods=["get"])
    def messages(self, request, pk=None):
        """50 tin gần nhất của nhóm, mới nhất trước."""
        group = self.get_object()
        qs = GroupMessage.objects.filter(group=group)[:50]
        return Response(GroupMessageSerializer(qs, many=True).data)


class GroupReplyDraftViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Hàng chờ duyệt bản nháp trả lời trong nhóm (rule 3: AI chỉ đề xuất)."""

    serializer_class = GroupReplyDraftSerializer
    permission_classes = [IsTenantMember, RolePermission]
    queryset = GroupReplyDraft.objects.select_related("group", "trigger_message")
    filterset_fields = ["status", "group"]
    action_roles = {"reject": "viewer", "send": "viewer"}

    def get_queryset(self):
        return super().get_queryset().filter(tenant=get_request_tenant(self.request))

    def _require_pending(self, draft) -> None:
        if draft.status != GroupReplyDraft.Status.PENDING:
            raise PermissionDenied("Bản nháp này đã được xử lý.")

    @extend_schema(request=None, responses=GroupReplyDraftSerializer)
    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        draft = self.get_object()
        self._require_pending(draft)
        draft.status = GroupReplyDraft.Status.REJECTED
        draft.handled_by = request.user
        draft.handled_at = timezone.now()
        draft.save(update_fields=["status", "handled_by", "handled_at"])
        return Response(self.get_serializer(draft).data)

    @extend_schema(request=SendDraftRequestSerializer, responses=GroupReplyDraftSerializer)
    @action(detail=True, methods=["post"])
    def send(self, request, pk=None):
        """Gửi bản nháp (có thể đã được sửa lại) vào nhóm ngay."""
        draft = self.get_object()
        self._require_pending(draft)
        serializer = SendDraftRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            draft = services.send_draft(
                draft, text=serializer.validated_data["text"], user=request.user
            )
        except services.SendNotAllowed as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        return Response(self.get_serializer(draft).data)
