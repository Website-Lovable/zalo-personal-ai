"""REST API for Nhóm Zalo: enable/disable a group, review and send reply drafts.

Mounted at ``/api/groups/`` and ``/api/group-drafts/`` (see ``config/urls.py``). Enabling a
group is the owner's written risk acknowledgement that it will be read and answered by the
assistant (CLAUDE.md rule 2); sending a draft is the human approval step (rule 3).
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Count, Max, Min, Q, Subquery
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.accounts.rbac import IsTenantMember, RolePermission
from apps.accounts.visibility import visible_to
from apps.channels.models import Channel, ChannelType
from apps.dashboard.prefs import hide_demo_in_lists
from common.audit import log_action
from common.limits import TIER_DISPLAY
from common.tenancy import get_request_tenant
from common.text import fold

from . import services
from .models import GroupMessage, GroupReplyDraft, GroupStatus, ZaloGroup
from .serializers import GroupMessageSerializer, GroupReplyDraftSerializer, ZaloGroupSerializer


class SendDraftRequestSerializer(serializers.Serializer):
    text = serializers.CharField(allow_blank=False)


class SyncGroupsRequestSerializer(serializers.Serializer):
    channel = serializers.IntegerField(required=False)


class SyncGroupsResponseSerializer(serializers.Serializer):
    groups = ZaloGroupSerializer(many=True)
    #: Kênh nào không lấy được nhóm, để giao diện báo rõ thay vì im lặng bỏ qua.
    warnings = serializers.ListField(child=serializers.CharField())


class ZaloGroupViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Danh sách nhóm Zalo và công tắc bật/tắt (rule 2: tenant phải xác nhận rủi ro).

    Groups are created only from the sidecar webhook (``services.get_or_create_group``), never
    through this API.
    """

    serializer_class = ZaloGroupSerializer
    permission_classes = [IsTenantMember, RolePermission]
    queryset = ZaloGroup.objects.select_related("channel")
    filterset_fields = ["status", "channel", "data_origin"]
    # Tìm theo tên có bỏ dấu, xử lý trong ``filter_queryset`` chứ không qua SearchFilter:
    # chủ tài khoản gõ "hoc vien" phải ra "Nhóm học viên" (xem ``_search_ids``).
    search_fields: list[str] = []
    action_roles = {
        "enable": "owner",
        "disable": "owner",
        "sync": "admin",
        "auto_send": "owner",
        # Cách trợ lý tự giới thiệu trong nhóm: chỉ chủ tài khoản được đổi.
        "update": "owner",
        "partial_update": "owner",
    }

    def get_queryset(self):
        tenant = get_request_tenant(self.request)
        # Cùng một nhóm Zalo thật có thể nằm trên nhiều kênh cá nhân của tenant (23/12/2026):
        # chỉ giữ bản đầu tiên theo TÊN, và chỉ cho những nhóm đã có tên — nhóm chưa kịp lấy tên
        # về thì tên rỗng, gộp theo tên sẽ nuốt mất hết trừ một nhóm.
        # Lọc quyền xem TRƯỚC khi gộp: nếu bản giữ lại nằm ở kênh người này không được cấp thì họ
        # sẽ mất luôn nhóm ở kênh của mình.
        visible = visible_to(
            self.request.user,
            ZaloGroup.objects.filter(tenant=tenant, channel__is_active=True),
        )
        keep_ids = (
            visible.exclude(name="").values("name").annotate(keep_id=Min("id")).values("keep_id")
        )
        return (
            super()
            .get_queryset()
            .filter(tenant=tenant, id__in=visible.values("id"))
            .filter(Q(name="") | Q(id__in=Subquery(keep_ids)))
            .annotate(
                pending_drafts=Count(
                    "drafts", filter=Q(drafts__status=GroupReplyDraft.Status.PENDING)
                ),
                last_sent_at=Max(
                    "drafts__handled_at", filter=Q(drafts__status=GroupReplyDraft.Status.SENT)
                ),
            )
            .order_by("-id")
        )

    def filter_queryset(self, queryset):
        """Lọc như thường, rồi lọc thêm theo ô tìm kiếm (bỏ dấu) nếu có ``?search=``."""
        queryset = super().filter_queryset(queryset)
        term = fold(self.request.query_params.get("search", ""))
        if not term:
            return queryset
        return queryset.filter(pk__in=self._search_ids(queryset, term))

    @staticmethod
    def _search_ids(queryset, term: str) -> list[int]:
        """Mã các nhóm có tên (bỏ dấu) hoặc mã nhóm chứa từ khóa.

        Bỏ dấu không làm được bằng SQL trên cả Postgres lẫn SQLite nếu chưa bật extension
        ``unaccent``, nên so sánh trong Python: một tenant chỉ có vài trăm đến vài nghìn nhóm
        nên đây là một truy vấn nhẹ (chỉ lấy id + tên), chạy mỗi lần gõ xong một từ.
        """
        rows = queryset.values_list("pk", "name", "zalo_group_id")
        return [pk for pk, name, gid in rows if term in fold(name) or term in fold(gid)]

    def _audit(self, verb: str, obj, *, tenant=None) -> None:
        log_action(f"zalo_group.{verb}", tenant=tenant or obj.tenant, obj=obj, request=self.request)

    @extend_schema(request=SyncGroupsRequestSerializer, responses=SyncGroupsResponseSerializer)
    @action(detail=False, methods=["post"])
    def sync(self, request):
        """Lấy lại danh sách nhóm hiện có từ tài khoản Zalo, không cần chờ có tin nhắn mới."""
        tenant = get_request_tenant(self.request)
        serializer = SyncGroupsRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        channels = Channel.objects.alive().filter(
            tenant=tenant, channel_type=ChannelType.ZALO_PERSONAL
        )
        channel_id = serializer.validated_data.get("channel")
        if channel_id:
            targets = list(channels.filter(pk=channel_id))
            if not targets:
                raise ValidationError({"detail": "Không tìm thấy kênh Zalo cá nhân."})
        else:
            # No channel picked: sync every personal channel of the tenant, so groups of all
            # connected accounts show up (a tenant may own several personal accounts).
            targets = list(channels.order_by("id"))
            if not targets:
                raise ValidationError({"detail": "Chưa kết nối kênh Zalo cá nhân."})
        errors = []
        synced = []
        for channel in targets:
            try:
                services.sync_groups(channel)
            except services.SyncFailed as exc:
                errors.append(f"{channel.name or 'Kênh ' + str(channel.pk)}: {exc}")
                continue
            synced.append(channel)
            self._audit("synced", channel, tenant=tenant)
        if not synced:
            raise ValidationError({"detail": " | ".join(errors)})
        groups = self.get_queryset().filter(channel__in=synced)
        # Partial success must be visible: an account that could not be read (logged out,
        # Zalo refused) used to be skipped silently, so the owner saw "đã đồng bộ" while a
        # whole account's groups were missing (field report 23/12/2026).
        return Response({"groups": self.get_serializer(groups, many=True).data, "warnings": errors})

    @extend_schema(request=None, responses=ZaloGroupSerializer)
    @action(detail=True, methods=["post"])
    def enable(self, request, pk=None):
        """Bật trợ lý cho nhóm này. Số nhóm đang chạy bị giới hạn theo gói dịch vụ."""
        group = self.get_object()
        tenant = get_request_tenant(self.request)
        limit = services.max_active_groups(tenant)
        active_count = ZaloGroup.objects.filter(
            tenant=tenant, status=GroupStatus.ACTIVE, channel__is_active=True
        ).count()
        if limit is not None and group.status != GroupStatus.ACTIVE and active_count >= limit:
            raise ValidationError(
                {
                    "detail": (
                        f"Gói {TIER_DISPLAY.get(tenant.subscription_tier, '')} chỉ cho phép chạy "
                        f"tối đa {limit} nhóm cùng lúc. Hãy tắt một nhóm khác hoặc nâng cấp gói."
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
        group.auto_send = False  # bật lại nhóm sau này phải tự xác nhận lại tự động gửi
        group.save(update_fields=["status", "auto_send", "updated_at"])
        services.sync_allowlist(group.channel)
        self._audit("disabled", group)
        return Response(self.get_serializer(group).data)

    @extend_schema(request=None, responses=ZaloGroupSerializer)
    @action(detail=True, methods=["post"], url_path="auto-send")
    def auto_send(self, request, pk=None):
        """Bật/tắt tự động gửi bản nháp cho nhóm này, không chờ duyệt từng tin.

        Mặc định TẮT (CLAUDE.md rule 3). Chỉ owner mới bật được, và chỉ cho nhóm đang chạy —
        đây là owner tự xác nhận rủi ro cho riêng nhóm đó, không áp dụng ngược cho nhóm khác.
        """
        group = self.get_object()
        if not group.is_active:
            raise ValidationError({"detail": "Chỉ bật tự động gửi cho nhóm đang chạy."})
        group.auto_send = not group.auto_send
        group.save(update_fields=["auto_send", "updated_at"])
        self._audit("auto_send_enabled" if group.auto_send else "auto_send_disabled", group)
        if group.auto_send and not group.introduced_at:
            # Nhóm mới bật: trợ lý tự giới thiệu một lần để cả nhóm biết mình là ai, giúp
            # được gì và lịch tặng quà ra sao (anh Sơn 16/12/2026).
            from apps.gifts.tasks import introduce_group_task

            transaction.on_commit(lambda: introduce_group_task.delay(group.pk))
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
    queryset = GroupReplyDraft.objects.select_related("group", "trigger_message", "handled_by")
    filterset_fields = ["status", "group"]
    # Sending into a customer group is never a "chỉ xem" action (ROLE_CAN in staff.js).
    action_roles = {"reject": "team_lead", "send": "team_lead", "counts": "viewer"}

    def get_queryset(self):
        tenant = get_request_tenant(self.request)
        qs = visible_to(self.request.user, super().get_queryset().filter(tenant=tenant))
        return hide_demo_in_lists(self, qs, tenant)

    @action(detail=False, methods=["get"])
    def counts(self, request):
        """Số bản nháp theo trạng thái (cho số trên các tab), có thể lọc ``?group=<id>``."""
        qs = self.get_queryset()
        group = request.query_params.get("group")
        if group:
            if not group.isdigit():
                raise ValidationError({"group": "Mã nhóm không hợp lệ."})
            qs = qs.filter(group_id=int(group))
        rows = qs.values("status").annotate(n=Count("id"))
        data = {status: 0 for status, _ in GroupReplyDraft.Status.choices}
        data.update({row["status"]: row["n"] for row in rows})
        return Response(data)

    def _require_pending(self, draft) -> None:
        if draft.status != GroupReplyDraft.Status.PENDING:
            raise PermissionDenied("Bản nháp này đã được xử lý.")

    @extend_schema(request=None, responses=GroupReplyDraftSerializer)
    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        draft = self.get_object()
        self._require_pending(draft)
        try:
            draft = services.reject_draft(draft, user=request.user)
        except services.SendNotAllowed as exc:
            raise PermissionDenied(str(exc)) from exc
        self._audit_draft("rejected", draft)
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
        self._audit_draft("sent", draft)
        return Response(self.get_serializer(draft).data)

    def _audit_draft(self, verb: str, draft) -> None:
        log_action(
            f"zalo_group.draft_{verb}",
            tenant=draft.tenant,
            obj=draft,
            changes={"group": draft.group.name, "group_id": draft.group_id},
            request=self.request,
        )
