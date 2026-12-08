from django.db.models import OuterRef, Q, Subquery
from django.db.models.functions import Substr
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.accounts.rbac import IsTenantMember, RolePermission, role_at_least
from apps.ai_engine import control
from common.audit import log_action
from common.tenancy import TenantScopedViewSet, get_request_tenant

from .models import Conversation, ConversationNote, Message, PendingOwnerSend
from .serializers import (
    ConversationNoteSerializer,
    ConversationSerializer,
    MessageSerializer,
    PendingOwnerSendSerializer,
    ReplySerializer,
    TakeoverSerializer,
)
from .services import ReplyNotAllowed, SendFailed, dispatch_reply


class ConversationViewSet(TenantScopedViewSet):
    queryset = Conversation.objects.select_related("contact", "channel")
    serializer_class = ConversationSerializer
    filterset_fields = [
        "channel",
        "contact",
        "status",
        "ai_enabled",
        "human_takeover",
        "data_origin",
    ]
    # ?search= on the contact's name or Zalo id (server side, so it scales past one page).
    search_fields = ["contact__display_name", "contact__zalo_user_id"]
    audit_prefix = "conversation"
    # Internal notes: every member reads them, staff and above write (checked in the action).
    action_roles = {"notes": "viewer", "delete_note": "staff"}

    # ?view= quick filters of the inbox (one at a time).
    VIEWS = {
        "hot": Q(is_hot_lead=True),
        "takeover": Q(human_takeover=True),
        "ai_off": Q(ai_enabled=False),
        "unanswered": Q(last_direction=Message.Direction.INBOUND),
    }

    def get_queryset(self):
        qs = super().get_queryset()
        # The newest message of each conversation, so the inbox can show a preview line
        # and tell which ones still wait for an answer.
        last = Message.objects.filter(conversation=OuterRef("pk")).order_by("-created_at", "-id")
        qs = qs.annotate(
            last_text=Subquery(last.annotate(t=Substr("content", 1, 160)).values("t")[:1]),
            last_direction=Subquery(last.values("direction")[:1]),
            last_is_ai=Subquery(last.values("is_ai_generated")[:1]),
            last_type=Subquery(last.values("message_type")[:1]),
        )
        view = self.request.query_params.get("view", "")
        if view == "mine":
            qs = qs.filter(assigned_to=self.request.user)
        elif view in self.VIEWS:
            qs = qs.filter(self.VIEWS[view])
        return qs

    # ?view= quick filters of the inbox (one at a time).
    VIEWS = {
        "hot": Q(is_hot_lead=True),
        "takeover": Q(human_takeover=True),
        "ai_off": Q(ai_enabled=False),
        "unanswered": Q(last_direction=Message.Direction.INBOUND),
    }

    def get_queryset(self):
        qs = super().get_queryset()
        # The newest message of each conversation, so the inbox can show a preview line
        # and tell which ones still wait for an answer.
        last = Message.objects.filter(conversation=OuterRef("pk")).order_by("-created_at", "-id")
        qs = qs.annotate(
            last_text=Subquery(last.annotate(t=Substr("content", 1, 160)).values("t")[:1]),
            last_direction=Subquery(last.values("direction")[:1]),
            last_is_ai=Subquery(last.values("is_ai_generated")[:1]),
            last_type=Subquery(last.values("message_type")[:1]),
        )
        view = self.request.query_params.get("view", "")
        if view == "mine":
            qs = qs.filter(assigned_to=self.request.user)
        elif view in self.VIEWS:
            qs = qs.filter(self.VIEWS[view])
        return qs

    @extend_schema(responses=MessageSerializer(many=True))
    @action(detail=True, methods=["get"])
    def messages(self, request, pk=None):
        conversation = self.get_object()
        qs = Message.objects.for_tenant(self.get_tenant()).filter(conversation=conversation)
        # ?latest=1: the newest page (still returned oldest-to-newest), so a long conversation
        # shows its recent messages instead of the first 100 ever sent.
        latest = request.query_params.get("latest") in ("1", "true")
        if latest:
            qs = qs.order_by("-created_at", "-id")
        page = self.paginate_queryset(qs)
        if latest:
            page = list(reversed(page))
        return self.get_paginated_response(MessageSerializer(page, many=True).data)

    @extend_schema(request=ReplySerializer, responses=MessageSerializer)
    @action(detail=True, methods=["post"])
    def reply(self, request, pk=None):
        """Staff reply written by a person (not AI), sent through the channel provider."""
        conversation = self.get_object()
        serializer = ReplySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = dispatch_reply(
                conversation, serializer.validated_data["text"], is_ai_generated=False
            )
        except ReplyNotAllowed as exc:
            raise ValidationError({"detail": "Liên hệ này không được phép nhận tin."}) from exc
        except SendFailed as exc:
            log_action(
                "message.send_failed",
                obj=conversation,
                changes={"error_code": exc.code, "error": str(exc)[:200]},
                request=request,
            )
            return Response({"detail": f"Zalo không nhận tin: {exc}"}, status=502)
        if result.pending is not None:
            log_action("message.reply_queued", obj=result.pending, request=request)
            return Response({"detail": "Đã đưa vào hộp 'Chờ chủ gửi'."}, status=202)
        log_action("message.sent_by_staff", obj=result.message, request=request)
        # A person is talking now: keep the AI quiet for a while (Blueprint C6 #8).
        control.auto_take_over(conversation, user=request.user)
        return Response(MessageSerializer(result.message).data, status=201)

    @extend_schema(request=TakeoverSerializer, responses=ConversationSerializer)
    @action(detail=True, methods=["post"])
    def takeover(self, request, pk=None):
        """Human takeover: the AI stops answering this conversation (optionally for N minutes)."""
        conversation = self.get_object()
        serializer = TakeoverSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        control.take_over(
            conversation,
            user=request.user,
            minutes=serializer.validated_data.get("minutes"),
            request=request,
        )
        return Response(self.get_serializer(conversation).data)

    @extend_schema(request=ConversationNoteSerializer, responses=ConversationNoteSerializer)
    @action(detail=True, methods=["get", "post"])
    def notes(self, request, pk=None):
        """Internal notes on the conversation: for the team only, never sent, never read by AI."""
        conversation = self.get_object()
        tenant = self.get_tenant()
        if request.method == "GET":
            qs = ConversationNote.objects.for_tenant(tenant).filter(conversation=conversation)
            page = self.paginate_queryset(qs.select_related("author"))
            return self.get_paginated_response(ConversationNoteSerializer(page, many=True).data)
        if not role_at_least(request.user.role, "staff"):
            raise PermissionDenied("Bạn không có quyền thêm ghi chú.")
        serializer = ConversationNoteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        note = serializer.save(
            tenant=tenant,
            conversation=conversation,
            author=request.user,
            data_origin=conversation.data_origin,
        )
        log_action("conversation.note_added", obj=note, request=request)
        return Response(ConversationNoteSerializer(note).data, status=201)

    @extend_schema(request=None, responses=None)
    @action(detail=True, methods=["delete"], url_path=r"notes/(?P<note_id>\d+)")
    def delete_note(self, request, pk=None, note_id=None):
        """Delete a note: its author, or an admin."""
        conversation = self.get_object()
        note = (
            ConversationNote.objects.for_tenant(self.get_tenant())
            .filter(conversation=conversation, pk=note_id)
            .first()
        )
        if note is None:
            raise NotFound("Không tìm thấy ghi chú.")
        if note.author_id != request.user.pk and not role_at_least(request.user.role, "admin"):
            raise PermissionDenied("Chỉ người viết hoặc quản trị viên được xóa ghi chú.")
        log_action("conversation.note_deleted", obj=note, request=request)
        note.delete()
        return Response(status=204)

    @extend_schema(request=None, responses=ConversationSerializer)
    @action(detail=True, methods=["post"])
    def release(self, request, pk=None):
        """Give the conversation back to the AI."""
        conversation = self.get_object()
        control.release(conversation, user=request.user, request=request)
        return Response(self.get_serializer(conversation).data)


class PendingOwnerSendViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """'Chờ chủ gửi' inbox for assist-mode channels."""

    serializer_class = PendingOwnerSendSerializer
    permission_classes = [IsTenantMember, RolePermission]
    filterset_fields = ["status", "channel", "conversation"]
    queryset = PendingOwnerSend.objects.select_related("conversation__contact", "reply_to")

    def get_queryset(self):
        return super().get_queryset().filter(tenant=get_request_tenant(self.request))

    def _handle(self, request, new_status, audit_action):
        item = self.get_object()
        if item.status != PendingOwnerSend.Status.PENDING:
            raise ValidationError({"status": "Mục này đã được xử lý."})
        item.status = new_status
        item.handled_by = request.user
        item.handled_at = timezone.now()
        item.save(update_fields=["status", "handled_by", "handled_at", "updated_at"])
        log_action(audit_action, obj=item, request=request)
        return Response(self.get_serializer(item).data)

    @extend_schema(request=None, responses=PendingOwnerSendSerializer)
    @action(detail=True, methods=["post"], url_path="mark-sent")
    def mark_sent(self, request, pk=None):
        return self._handle(request, PendingOwnerSend.Status.SENT_BY_OWNER, "owner_send.sent")

    @extend_schema(request=None, responses=PendingOwnerSendSerializer)
    @action(detail=True, methods=["post"])
    def dismiss(self, request, pk=None):
        return self._handle(request, PendingOwnerSend.Status.DISMISSED, "owner_send.dismissed")
