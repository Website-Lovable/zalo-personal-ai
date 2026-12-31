from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import permissions, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.rbac import IsTenantMember, RolePermission
from apps.accounts.visibility import visible_to
from common.audit import log_action
from common.tenancy import get_request_tenant

from . import control, explain, pipeline, skills
from .llm import LLMError, build_provider
from .models import AIControl, AIReplyLog, CommunicationStyle, OwnerProfile, TenantLLMConfig
from .prompt import REPLY_SCHEMA
from .serializers import (
    AIControlSerializer,
    AIReplyLogSerializer,
    AISkillUpdateSerializer,
    CommunicationStyleSerializer,
    EmergencyStopSerializer,
    OperatorAISkillUpdateSerializer,
    OwnerProfileSerializer,
    PreviewRequestSerializer,
    PreviewResponseSerializer,
    TenantLLMConfigSerializer,
    TestLLMConnectionSerializer,
)


class _TenantSingletonView(APIView):
    """GET/PUT/PATCH a one-per-tenant settings object (created on first access)."""

    permission_classes = [IsTenantMember, RolePermission]
    model = None
    serializer_class = None
    audit_action = ""

    def get_object(self):
        obj, _ = self.model.objects.get_or_create(tenant=get_request_tenant(self.request))
        return obj

    def get(self, request):
        return Response(self.serializer_class(self.get_object()).data)

    def _write(self, request, partial):
        obj = self.get_object()
        serializer = self.serializer_class(obj, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        log_action(
            self.audit_action, obj=obj, changes=dict(serializer.validated_data), request=request
        )
        return Response(serializer.data)

    def put(self, request):
        return self._write(request, partial=False)

    def patch(self, request):
        return self._write(request, partial=True)


@extend_schema(request=OwnerProfileSerializer, responses=OwnerProfileSerializer)
class OwnerProfileView(_TenantSingletonView):
    model = OwnerProfile
    serializer_class = OwnerProfileSerializer
    audit_action = "ai_profile.updated"

    def _write(self, request, partial):
        before = self.get_object().knowledge_url
        response = super()._write(request, partial)
        profile = self.get_object()
        if profile.knowledge_url != before:
            # Bộ não V5.6: read the owner's new website now, not at the next weekly run.
            from .tasks import refresh_owner_site

            transaction.on_commit(lambda: refresh_owner_site.delay(profile.pk))
        return response


@extend_schema(request=CommunicationStyleSerializer, responses=CommunicationStyleSerializer)
class CommunicationStyleView(_TenantSingletonView):
    model = CommunicationStyle
    serializer_class = CommunicationStyleSerializer
    audit_action = "ai_style.updated"


class AIControlView(APIView):
    """GET status of the AI switches; PATCH reply policy (owner)."""

    permission_classes = [IsTenantMember, RolePermission]
    write_role = "owner"

    @extend_schema(responses=AIControlSerializer)
    def get(self, request):
        return Response(AIControlSerializer(AIControl.for_tenant(get_request_tenant(request))).data)

    @extend_schema(request=AIControlSerializer, responses=AIControlSerializer)
    def patch(self, request):
        obj = AIControl.for_tenant(get_request_tenant(request))
        serializer = AIControlSerializer(obj, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        log_action(
            "ai_control.updated", obj=obj, changes=dict(serializer.validated_data), request=request
        )
        return Response(serializer.data)


class EmergencyStopView(APIView):
    """Emergency stop: every AI reply and draft for this tenant stops at once (admin+)."""

    permission_classes = [IsTenantMember, RolePermission]
    write_role = "admin"

    @extend_schema(request=EmergencyStopSerializer, responses=AIControlSerializer)
    def post(self, request):
        serializer = EmergencyStopSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        obj = control.emergency_stop(
            get_request_tenant(request),
            user=request.user,
            reason=serializer.validated_data.get("reason", ""),
            request=request,
        )
        return Response(AIControlSerializer(obj).data)


class ResumeView(APIView):
    """Turn the AI back on after an emergency stop (owner only)."""

    permission_classes = [IsTenantMember, RolePermission]
    write_role = "owner"

    @extend_schema(request=None, responses=AIControlSerializer)
    def post(self, request):
        obj = control.resume(get_request_tenant(request), user=request.user, request=request)
        return Response(AIControlSerializer(obj).data)


class PreviewView(APIView):
    """Dry run: what would the AI reply to the latest message of a conversation? Sends nothing."""

    permission_classes = [IsTenantMember, RolePermission]
    write_role = "admin"

    @extend_schema(request=PreviewRequestSerializer, responses=PreviewResponseSerializer)
    def post(self, request):
        from apps.conversations.models import Conversation

        serializer = PreviewRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        tenant = get_request_tenant(request)
        try:
            if data.get("text"):
                channel = self._channel(tenant, data.get("channel"))
                decision, draft, would_answer = pipeline.preview_text(
                    tenant,
                    channel,
                    data["text"],
                    data["relationship"],
                    data.get("contact_name", ""),
                )
                log_action(
                    "ai.preview_text",
                    obj=channel,
                    changes={"chars": len(data["text"]), "relationship": data["relationship"]},
                    request=request,
                )
            else:
                conversation = get_object_or_404(
                    Conversation.objects.select_related("contact", "channel", "tenant"),
                    pk=data["conversation"],
                    tenant=tenant,
                )
                decision, draft = pipeline.preview(conversation)
                would_answer = not decision.skip
        except LLMError as exc:
            return Response({"detail": f"Không gọi được mô hình AI: {exc}"}, status=502)
        return Response(
            {
                "action": decision.action,
                "skip": not would_answer,
                "reasons": decision.reasons,
                "draft": draft.draft,
                "confidence": draft.confidence,
                "model": draft.model,
                "decision_label": explain.DECISIONS.get(decision.action, decision.action),
                "reasons_text": explain.reasons_text(decision.reasons),
                "image": bool(draft.image),
                "song": bool(draft.song),
                "reaction": draft.reaction,
            }
        )

    @staticmethod
    def _channel(tenant, channel_id):
        from apps.channels.models import Channel

        channels = Channel.objects.for_tenant(tenant).alive()
        if channel_id:
            channel = channels.filter(pk=channel_id).first()
            if channel is None:
                raise NotFound("Không tìm thấy kênh.")
            return channel
        channel = (
            channels.filter(status=Channel.Status.ACTIVE).order_by("-id").first()
            or channels.order_by("-id").first()
        )
        if channel is None:
            raise ValidationError({"detail": "Cần kết nối ít nhất một kênh Zalo để thử AI."})
        return channel


class AIReplyLogViewSet(viewsets.ReadOnlyModelViewSet):
    """What the AI decided for each inbound message, and why."""

    serializer_class = AIReplyLogSerializer
    permission_classes = [IsTenantMember, RolePermission]
    filterset_fields = ["outcome", "conversation", "decision", "output_message"]
    queryset = AIReplyLog.objects.select_related("matched_rule")

    def get_queryset(self):
        qs = super().get_queryset().filter(tenant=get_request_tenant(self.request))
        return visible_to(self.request.user, qs)

    @extend_schema(
        parameters=[OpenApiParameter("message", int, description="id tin AI đã gửi")],
        responses=AIReplyLogSerializer,
    )
    @action(detail=False, methods=["get"])
    def why(self, request):
        """ "Vì sao?": the run behind one sent message (auto-sent or sent after approval)."""
        try:
            message_id = int(request.query_params.get("message", ""))
        except ValueError as exc:
            raise ValidationError({"message": "Cần id tin nhắn."}) from exc
        run = (
            self.get_queryset()
            .filter(Q(output_message_id=message_id) | Q(approval__sent_message_id=message_id))
            .order_by("-id")
            .first()
        )
        if run is None:
            raise NotFound("Không có nhật ký AI cho tin này.")
        return Response(self.get_serializer(run).data)


class AISkillsView(APIView):
    """Kỹ năng AI: each paid skill with its switch, monthly cap, usage and cost (owner edits)."""

    permission_classes = [IsTenantMember, RolePermission]
    write_role = "owner"

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response(_skills_payload(get_request_tenant(request)))

    @extend_schema(request=AISkillUpdateSerializer, responses=OpenApiTypes.OBJECT)
    def patch(self, request):
        serializer = AISkillUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        tenant = get_request_tenant(request)
        skill = data.pop("skill")
        current = skills.setting_for(tenant, skill)
        if current.operator_disabled and data.get("enabled"):
            raise ValidationError({"detail": "Kỹ năng này đang bị nhà cung cấp khóa."})
        cap = current.operator_cap
        wanted = data.get("monthly_limit")
        if cap is not None and wanted is not None and wanted > cap:
            raise ValidationError({"monthly_limit": f"Tối đa {cap} mỗi tháng theo gói của bạn."})
        setting = skills.update(tenant, skill, **data)
        log_action(
            "ai_skill.updated", obj=setting, changes={"skill": skill, **data}, request=request
        )
        return Response(_skills_payload(tenant))


class OperatorAISkillsView(APIView):
    """Operator Console: caps and blocks of one tenant's AI skills (Django staff only)."""

    permission_classes = [permissions.IsAdminUser]

    def _tenant(self, pk):
        from apps.accounts.models import Tenant

        return get_object_or_404(Tenant, pk=pk)

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request, pk):
        tenant = self._tenant(pk)
        return Response(
            {"tenant": {"id": tenant.pk, "name": tenant.name}, **_skills_payload(tenant)}
        )

    @extend_schema(request=OperatorAISkillUpdateSerializer, responses=OpenApiTypes.OBJECT)
    def patch(self, request, pk):
        tenant = self._tenant(pk)
        serializer = OperatorAISkillUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        skill = data.pop("skill")
        setting = skills.update(tenant, skill, **data)
        log_action(
            "operator.ai_skill_updated",
            obj=setting,
            changes={"skill": skill, "tenant_id": tenant.pk, **data},
            request=request,
            tenant=tenant,
        )
        return Response(
            {"tenant": {"id": tenant.pk, "name": tenant.name}, **_skills_payload(tenant)}
        )


class TenantLLMConfigView(_TenantSingletonView):
    """ "Kết nối AI riêng của khách" (28/12/2026): chọn nhà cung cấp + khóa của chính khách.

    Lựa chọn kỹ thuật thuần túy — KHÔNG đổi giá gói thuê (anh Sơn chốt 28/12/2026).
    """

    model = TenantLLMConfig
    serializer_class = TenantLLMConfigSerializer
    audit_action = "ai_llm_config.updated"
    write_role = "owner"

    def get_object(self):
        return TenantLLMConfig.for_tenant(get_request_tenant(self.request))

    def _write(self, request, partial):
        response = super()._write(request, partial)
        # Đổi cấu hình thì lần "Kiểm tra kết nối" trước không còn đáng tin.
        TenantLLMConfig.objects.filter(pk=self.get_object().pk).update(
            last_verified_at=None, last_verified_ok=None, last_error_kind=""
        )
        return response


class TestLLMConnectionView(APIView):
    """Nút "Kiểm tra kết nối": thử 1 cấu hình khóa riêng TRƯỚC khi lưu, không lưu gì cả."""

    permission_classes = [IsTenantMember, RolePermission]
    write_role = "owner"

    @extend_schema(request=TestLLMConnectionSerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        from .llm import LLMMessage

        serializer = TestLLMConnectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            provider = build_provider(
                data["provider"],
                data["api_key"],
                base_url=data.get("base_url", ""),
                model_name=data.get("model_name", ""),
            )
            # Same JSON schema as a real reply: an endpoint that cannot do structured output
            # must fail here, not silently fall back to the platform key later.
            provider.generate(
                [LLMMessage(role="user", content="Chào, đây là tin thử kết nối.")],
                max_tokens=256,
                json_schema=REPLY_SCHEMA,
            )
        except LLMError as exc:
            self._log(request, data, ok=False, kind=exc.kind)
            return Response({"ok": False, "kind": exc.kind, "detail": str(exc)}, status=200)
        self._log(request, data, ok=True, kind="")
        return Response({"ok": True, "kind": "", "detail": "Kết nối thành công."})

    @staticmethod
    def _log(request, data, *, ok: bool, kind: str):
        from django.utils import timezone

        tenant = get_request_tenant(request)
        config = TenantLLMConfig.for_tenant(tenant)
        if config.provider == data["provider"]:
            # Chỉ ghi lại kết quả nếu đang thử đúng nhà cung cấp đã lưu (tránh hiển thị nhầm).
            TenantLLMConfig.objects.filter(pk=config.pk).update(
                last_verified_at=timezone.now(), last_verified_ok=ok, last_error_kind=kind
            )
        log_action(
            "ai_llm_config.tested",
            obj=config,
            changes={"provider": data["provider"], "ok": ok, "kind": kind},
            request=request,
        )


def _skills_payload(tenant) -> dict:
    rows = skills.overview(tenant)
    return {
        "month": skills.month_start().strftime("%m/%Y"),
        "results": rows,
        "total_cost_vnd": sum(r["cost_this_month_vnd"] for r in rows),
    }
