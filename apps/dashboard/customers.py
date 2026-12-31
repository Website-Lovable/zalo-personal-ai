"""V6.0 phase 3 API: leads, AI-made image/song library, global search, monthly value.

Every query is scoped to the caller's tenant (CLAUDE.md rule 1): viewsets filter by
``request.user.tenant`` and the search view only reads through ``for_tenant``. Customer data
is then narrowed to what the member may see (``apps.accounts.visibility``).
"""

from __future__ import annotations

import re

from django.db.models import Count, Q
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.rbac import IsTenantMember, RolePermission, role_at_least
from apps.accounts.visibility import visible_to
from apps.channels.identity import channel_identity
from apps.contacts.models import Contact, ContactGroup
from apps.conversations.models import Message
from apps.design.models import DesignImage
from apps.groups.models import ZaloGroup
from apps.integrations.crs.models import CRSLead
from apps.music.models import Song
from common.audit import log_action
from common.tenancy import get_request_tenant

from . import value


class TenantReadOnlyViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    permission_classes = [IsTenantMember, RolePermission]

    def get_queryset(self):
        qs = super().get_queryset().filter(tenant=get_request_tenant(self.request))
        return visible_to(self.request.user, qs)


# --- Leads (CRSLead) ---------------------------------------------------------------------


class LeadSerializer(serializers.ModelSerializer):
    contact_name = serializers.CharField(source="contact.display_name", default="", read_only=True)
    channel_name = serializers.CharField(source="channel.name", default="", read_only=True)
    channel_identity = serializers.SerializerMethodField()

    def get_channel_identity(self, obj) -> dict:
        return channel_identity(obj.channel) if obj.channel_id else {}

    class Meta:
        model = CRSLead
        fields = [
            "id",
            "phone",
            "full_name",
            "company",
            "role",
            "need_group",
            "call_now",
            "field",
            "scale",
            "problem",
            "summary",
            "source",
            "status",
            "action",
            "crs_lead_id",
            "attempts",
            "last_error",
            "notify_status",
            "captured_at",
            "sent_at",
            "conversation",
            "contact",
            "contact_name",
            "channel_name",
            "channel_identity",
            "data_origin",
        ]
        read_only_fields = fields


class LeadViewSet(TenantReadOnlyViewSet):
    """Khách để lại số điện thoại, và trạng thái đẩy sang CRS."""

    queryset = CRSLead.objects.select_related("contact", "channel")
    serializer_class = LeadSerializer
    read_role = "staff"  # phone numbers: not for read-only viewers
    action_roles = {"retry": "admin", "backfill": "admin"}
    filterset_fields = ["status", "call_now", "action", "data_origin"]
    search_fields = ["phone", "full_name", "company", "need_group", "problem", "summary"]

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["get"])
    def counts(self, request):
        """Number of leads per status, for the filter tabs."""
        qs = super().get_queryset()
        rows = qs.values("status").annotate(n=Count("id"))
        data = {s: 0 for s in CRSLead.Status.values}
        data |= {r["status"]: r["n"] for r in rows}
        data["all"] = sum(data.values())
        data["call_now"] = qs.filter(call_now=True).count()
        # Đợt A: with no customer-management software connected, the UI hides the tabs that
        # only talk about pushing leads there.
        from apps.integrations.crs import services
        from apps.integrations.crs.models import CRSSettings

        tenant = get_request_tenant(request)
        config = CRSSettings.objects.for_tenant(tenant).first()
        data["crs_enabled"] = services.enabled()  # the platform switch
        data["crs_connected"] = services.push_on(tenant, config, counting=False)
        data["email_enabled"] = config is not None and config.notify_email
        return Response(data)

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    @action(detail=False, methods=["post"])
    def backfill(self, request):
        """List numbers typed in earlier chats. Nothing is sent anywhere."""
        from apps.integrations.crs import services

        added = services.backfill_leads(get_request_tenant(request))
        log_action("crs.leads_backfilled", request=request, changes={"added": added})
        return Response({"added": added})

    @extend_schema(request=None, responses=LeadSerializer)
    @action(detail=True, methods=["post"])
    def retry(self, request, pk=None):
        """Push a failed or held lead to the CRS again (same safety checks as the first time)."""
        from apps.integrations.crs import services

        lead = self.get_object()
        if lead.status == CRSLead.Status.SENT or lead.status == CRSLead.Status.PENDING:
            raise ValidationError({"status": "Lead này đã hoặc đang được chuyển."})
        from apps.integrations.crs.models import CRSSettings

        config = CRSSettings.objects.for_tenant(lead.tenant).first()
        if lead.status == CRSLead.Status.SAVED and not services.push_on(lead.tenant, config):
            raise ValidationError({"status": "Chưa nối phần mềm quản lý khách."})
        lead.status, lead.attempts, lead.last_error = CRSLead.Status.PENDING, 0, ""
        lead.save(update_fields=["status", "attempts", "last_error", "updated_at"])
        log_action("crs.lead_retry", obj=lead, request=request, changes={"lead_id": lead.pk})
        services._enqueue(lead.pk)
        return Response(self.get_serializer(lead).data)


# --- Library: AI-made images and songs ----------------------------------------------------


class DesignImageSerializer(serializers.ModelSerializer):
    contact_name = serializers.CharField(
        source="conversation.contact.display_name", default="", read_only=True
    )
    has_image = serializers.SerializerMethodField()

    class Meta:
        model = DesignImage
        fields = [
            "id",
            "kind",
            "title",
            "text",
            "status",
            "provider",
            "error",
            "conversation",
            "contact_name",
            "has_image",
            "created_at",
            "data_origin",
        ]
        read_only_fields = fields

    def get_has_image(self, obj) -> bool:
        return bool(obj.has_image)


class DesignImageViewSet(TenantReadOnlyViewSet):
    queryset = (
        DesignImage.objects.select_related("conversation__contact")
        .defer("image")
        .order_by("-created_at", "-pk")
    )
    lookup_value_regex = r"\d+"
    serializer_class = DesignImageSerializer
    filterset_fields = ["kind", "status", "data_origin"]
    search_fields = ["title", "text", "conversation__contact__display_name"]

    def get_queryset(self):
        return super().get_queryset().annotate(has_image=Count("pk", filter=Q(image__isnull=False)))

    @extend_schema(responses={200: OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def file(self, request, pk=None):
        item = (
            visible_to(request.user, DesignImage.objects.for_tenant(get_request_tenant(request)))
            .filter(pk=pk)
            .values_list("image", flat=True)
            .first()
        )
        if not item:
            raise NotFound("Ảnh này không còn bản lưu.")
        resp = HttpResponse(bytes(item), content_type="image/jpeg")
        resp["Content-Disposition"] = f'inline; filename="anh-ai-{pk}.jpg"'
        resp["Cache-Control"] = "private, max-age=3600"
        return resp


class SongSerializer(serializers.ModelSerializer):
    contact_name = serializers.CharField(
        source="conversation.contact.display_name", default="", read_only=True
    )
    has_audio = serializers.SerializerMethodField()

    class Meta:
        model = Song
        fields = [
            "id",
            "title",
            "style",
            "lyrics",
            "seconds",
            "status",
            "provider",
            "error",
            "conversation",
            "contact_name",
            "has_audio",
            "created_at",
            "data_origin",
        ]
        read_only_fields = fields

    def get_has_audio(self, obj) -> bool:
        return bool(obj.has_audio)


class SongViewSet(TenantReadOnlyViewSet):
    queryset = (
        Song.objects.select_related("conversation__contact")
        .defer("audio")
        .order_by("-created_at", "-pk")
    )
    lookup_value_regex = r"\d+"
    serializer_class = SongSerializer
    filterset_fields = ["status", "data_origin"]
    search_fields = ["title", "lyrics", "conversation__contact__display_name"]

    def get_queryset(self):
        return super().get_queryset().annotate(has_audio=Count("pk", filter=Q(audio__isnull=False)))

    @extend_schema(responses={200: OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def file(self, request, pk=None):
        item = (
            visible_to(request.user, Song.objects.for_tenant(get_request_tenant(request)))
            .filter(pk=pk)
            .values_list("audio", flat=True)
            .first()
        )
        if not item:
            raise NotFound("Bài hát này chưa có bản thu.")
        resp = HttpResponse(bytes(item), content_type="audio/mpeg")
        resp["Content-Disposition"] = f'attachment; filename="bai-hat-ai-{pk}.mp3"'
        return resp


# --- Global search -----------------------------------------------------------------------

SEARCH_MIN = 2
SEARCH_LIMIT = 8


def _snippet(text: str, q: str, width: int = 70) -> str:
    i = text.lower().find(q.lower())
    if i < 0:
        return text[: width * 2]
    start = max(0, i - width)
    return (
        ("…" if start else "")
        + text[start : i + len(q) + width]
        + ("…" if i + len(q) + width < len(text) else "")
    )


class SearchView(APIView):
    """One box for names, phone numbers, message text and groups."""

    permission_classes = [IsTenantMember]

    @extend_schema(
        tags=["dashboard"],
        parameters=[OpenApiParameter("q", str, description="Ít nhất 2 ký tự")],
        responses=OpenApiTypes.OBJECT,
    )
    def get(self, request):
        q = (request.query_params.get("q") or "").strip()[:100]
        if len(q) < SEARCH_MIN:
            return Response({"q": q, "contacts": [], "leads": [], "messages": [], "groups": []})
        tenant = get_request_tenant(request)
        role = request.user.role
        phone = ""
        if re.fullmatch(r"[\d\s+.\-]{4,}", q):  # looks like (part of) a phone number
            digits = re.sub(r"\D", "", q)
            if digits.startswith("84"):
                digits = digits[2:]
            phone = digits.lstrip("0")

        contacts = visible_to(request.user, Contact.objects.for_tenant(tenant)).filter(
            Q(display_name__icontains=q) | Q(zalo_user_id=q) | Q(crs_customer_id=q)
        )[:SEARCH_LIMIT]
        out = {
            "q": q,
            "contacts": [
                {"id": c.id, "name": c.display_name, "relationship": c.relationship_type}
                for c in contacts
            ],
            "leads": [],
            "messages": [],
            "groups": [],
        }
        if role_at_least(role, "staff"):
            cond = Q(full_name__icontains=q) | Q(company__icontains=q)
            if phone:
                cond |= Q(phone__contains=phone)
            leads = visible_to(request.user, CRSLead.objects.for_tenant(tenant)).filter(cond)[
                :SEARCH_LIMIT
            ]
            out["leads"] = [
                {
                    "id": lead.id,
                    "phone": lead.phone,
                    "name": lead.full_name,
                    "need": lead.need_group or lead.problem,
                    "conversation": lead.conversation_id,
                    "status": lead.status,
                }
                for lead in leads
            ]
        msgs = (
            visible_to(request.user, Message.objects.for_tenant(tenant))
            .filter(content__icontains=q)
            .select_related("conversation__contact")
            .order_by("-created_at")[:SEARCH_LIMIT]
        )
        out["messages"] = [
            {
                "id": m.id,
                "conversation": m.conversation_id,
                "contact": m.conversation.contact.display_name,
                "direction": m.direction,
                "snippet": _snippet(m.content, q),
                "at": m.created_at,
            }
            for m in msgs
        ]
        groups = [
            {
                "id": g.id,
                "name": g.name,
                "kind": "contact_group",
                "href": f"#/contact-groups/{g.id}",
            }
            for g in ContactGroup.objects.for_tenant(tenant).filter(name__icontains=q)[:5]
        ]
        if role_at_least(role, "team_lead"):
            groups += [
                {"id": g.id, "name": g.name, "kind": "zalo_group", "href": "#/groups"}
                for g in visible_to(request.user, ZaloGroup.objects.for_tenant(tenant)).filter(
                    name__icontains=q
                )[:5]
            ]
        out["groups"] = groups
        return Response(out)


# --- Monthly value -----------------------------------------------------------------------


class ValueView(APIView):
    """ "Giá trị tháng này" card. PATCH turns the weekly email on/off (owner)."""

    permission_classes = [IsTenantMember]

    @extend_schema(tags=["dashboard"], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        tenant = get_request_tenant(request)
        data = value.month_value(tenant)
        data["weekly_email"] = value.weekly_email_on(tenant)
        return Response(data)

    @extend_schema(tags=["dashboard"], request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    def patch(self, request):
        if not role_at_least(request.user.role, "owner"):
            return Response({"detail": "Chỉ chủ tài khoản đổi được."}, status=403)
        on = request.data.get("weekly_email")
        if not isinstance(on, bool):
            raise ValidationError({"weekly_email": "Cần true hoặc false."})
        tenant = get_request_tenant(request)
        tenant.settings = {**(tenant.settings or {}), "weekly_value_email": on}
        tenant.save(update_fields=["settings", "updated_at"])
        log_action(
            "dashboard.weekly_email_toggled", tenant=tenant, request=request, changes={"on": on}
        )
        return Response({"weekly_email": on})
