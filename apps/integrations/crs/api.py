"""What a customer sets up themselves for new leads: e-mail, their own CRS (webhook) and
read-only API keys for their tools.

Only the signed webhook can be configured here. The ``external_leads`` and ``zalobot``
adapters use keys held by the platform's .env, so only the platform admin selects them.
"""

from __future__ import annotations

import hashlib
import re
import secrets

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed, NotFound, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.rbac import IsTenantMember, RolePermission
from common.audit import log_action
from common.models import DataOrigin
from common.tenancy import get_request_tenant

from . import services
from .adapters import CRSError, WebhookAdapter, check_webhook_url
from .models import CRSLead, CRSSettings, LeadApiKey

PLATFORM_ADAPTERS = (CRSSettings.Adapter.EXTERNAL_LEADS, CRSSettings.Adapter.ZALOBOT)
MAX_RECIPIENTS = 5
MAX_KEYS = 5
KEY_PREFIX = "zlv_"


def _current(tenant) -> CRSSettings:
    """The stored settings, or unsaved ones with everything off."""
    found = CRSSettings.objects.for_tenant(tenant).first()
    return found or CRSSettings(tenant=tenant, enabled=False, notify_email=False)


def _managed(config: CRSSettings) -> bool:
    return config.enabled and config.adapter in PLATFORM_ADAPTERS


def _delivery_payload(tenant) -> dict:
    config = _current(tenant)
    managed = _managed(config)
    probe = CRSSettings(tenant=tenant, notify_email=True, email_recipients="")
    return {
        "email_enabled": config.notify_email,
        "email_recipients": config.email_recipients,
        "default_emails": services.email_recipients(probe),
        "webhook_enabled": config.enabled and config.adapter == CRSSettings.Adapter.WEBHOOK,
        "webhook_url": config.webhook_url,
        "has_webhook_secret": bool(config.webhook_secret),
        "crs_available": services.enabled(),
        "managed": managed,
        "zalo_notice": bool(config.notify_channel_id and config.notify_zalo_user_id),
    }


class DeliverySerializer(serializers.Serializer):
    email_enabled = serializers.BooleanField()
    email_recipients = serializers.CharField(max_length=500, allow_blank=True, default="")
    webhook_enabled = serializers.BooleanField(default=False)
    webhook_url = serializers.URLField(max_length=200, allow_blank=True, default="")
    webhook_secret = serializers.CharField(max_length=200, allow_blank=True, default="")

    def validate_email_recipients(self, value: str) -> str:
        addresses = [a for a in re.split(r"[,;\s]+", value) if a]
        if len(addresses) > MAX_RECIPIENTS:
            raise ValidationError(f"Tối đa {MAX_RECIPIENTS} địa chỉ email.")
        for address in addresses:
            try:
                validate_email(address)
            except DjangoValidationError as exc:
                raise ValidationError(f"Địa chỉ email không hợp lệ: {address}") from exc
        return ", ".join(addresses)


class LeadDeliveryView(APIView):
    """GET/PUT "Chuyển khách mới": e-mail and the tenant's own CRS webhook."""

    permission_classes = [IsTenantMember, RolePermission]
    read_role = "admin"
    write_role = "owner"  # customer data leaves the app

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response(_delivery_payload(get_request_tenant(request)))

    @extend_schema(request=DeliverySerializer, responses=OpenApiTypes.OBJECT)
    def put(self, request):
        tenant = get_request_tenant(request)
        serializer = DeliverySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        config = _current(tenant)
        config.notify_email = data["email_enabled"]
        config.email_recipients = data["email_recipients"]
        if not _managed(config):  # a platform-managed CRS connection is left as it is
            self._apply_webhook(config, data)
        config.save()
        log_action(
            "lead_delivery.updated",
            obj=config,
            request=request,
            changes={
                "email": config.notify_email,
                "webhook": config.enabled and config.adapter == CRSSettings.Adapter.WEBHOOK,
            },
        )
        return Response(_delivery_payload(tenant))

    @staticmethod
    def _apply_webhook(config: CRSSettings, data: dict) -> None:
        url = data["webhook_url"]
        if data["webhook_secret"]:
            config.webhook_secret = data["webhook_secret"]
        config.webhook_url = url
        if not data["webhook_enabled"]:
            config.enabled = False
            return
        if not services.enabled():
            raise ValidationError(
                {"webhook_enabled": "Kết nối CRS chưa mở trên hệ thống. Liên hệ hỗ trợ để bật."}
            )
        if not url:
            raise ValidationError({"webhook_url": "Nhập địa chỉ nhận dữ liệu của CRS."})
        private_ok = settings.CRS_WEBHOOK_ALLOW_PRIVATE
        if not url.startswith("https://") and not private_ok:
            raise ValidationError({"webhook_url": "Địa chỉ phải bắt đầu bằng https://"})
        try:
            check_webhook_url(url)
        except CRSError as exc:
            raise ValidationError(
                {"webhook_url": "Địa chỉ không dùng được: phải là địa chỉ công khai."}
            ) from exc
        config.adapter = CRSSettings.Adapter.WEBHOOK
        config.enabled = True
        config.test_mode = False  # the owner switches it on himself: real leads go out


class TestDeliverySerializer(serializers.Serializer):
    target = serializers.ChoiceField(choices=["email", "webhook"])


class LeadDeliveryTestView(APIView):
    """ "Gửi thử": a clearly marked sample to the e-mail addresses or the webhook."""

    permission_classes = [IsTenantMember, RolePermission]
    write_role = "owner"
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "lead_test"

    @extend_schema(request=TestDeliverySerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        serializer = TestDeliverySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = serializer.validated_data["target"]
        config = _current(get_request_tenant(request))
        ok, detail = self._email(config) if target == "email" else self._webhook(config)
        log_action(
            "lead_delivery.tested",
            request=request,
            obj=config if config.pk else None,
            changes={"target": target, "ok": ok},
        )
        return Response({"ok": ok, "detail": detail})

    @staticmethod
    def _email(config):
        emails = services.email_recipients(config)
        if not emails:
            return False, "Chưa có địa chỉ email nào để nhận."
        sent = send_mail(
            subject=f"[{settings.PRODUCT_NAME}] Email thử báo khách mới",
            message="Đây là email thử. Khi khách để lại số điện thoại, bạn sẽ nhận email "
            "giống thế này kèm tên, số và nhu cầu của khách.",
            from_email=None,
            recipient_list=emails,
            fail_silently=True,
        )
        if not sent:
            return False, "Không gửi được email. Liên hệ hỗ trợ."
        return True, "Đã gửi email thử tới " + ", ".join(emails)

    @staticmethod
    def _webhook(config):
        if not config.webhook_url or _managed(config):
            return False, "Lưu địa chỉ nhận dữ liệu trước rồi bấm gửi thử."
        sample = {
            "full_name": "Khách thử",
            "phone": "0900000000",
            "need": {"summary": "Dữ liệu thử từ " + settings.PRODUCT_NAME},
            "data_origin": DataOrigin.DEMO,
        }
        try:
            WebhookAdapter(config)._send("lead.test", sample)
        except CRSError as exc:
            status = re.match(r"http (\d{3})", str(exc))
            if status:
                return False, f"CRS trả lỗi {status.group(1)}."
            return False, "Không kết nối được tới địa chỉ này."
        return True, "CRS đã nhận dữ liệu thử."


# --- API keys ------------------------------------------------------------------------------


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class LeadApiKeySerializer(serializers.ModelSerializer):
    class Meta:
        model = LeadApiKey
        fields = ["id", "name", "prefix", "created_at", "last_used_at"]
        read_only_fields = ["id", "prefix", "created_at", "last_used_at"]


class LeadApiKeyListView(APIView):
    permission_classes = [IsTenantMember, RolePermission]
    read_role = "owner"
    write_role = "owner"

    @extend_schema(responses=LeadApiKeySerializer(many=True))
    def get(self, request):
        keys = LeadApiKey.objects.for_tenant(get_request_tenant(request)).filter(
            revoked_at__isnull=True
        )
        return Response(LeadApiKeySerializer(keys, many=True).data)

    @extend_schema(request=LeadApiKeySerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        tenant = get_request_tenant(request)
        serializer = LeadApiKeySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        active = LeadApiKey.objects.for_tenant(tenant).filter(revoked_at__isnull=True)
        if active.count() >= MAX_KEYS:
            raise ValidationError({"name": f"Tối đa {MAX_KEYS} khóa. Thu hồi khóa cũ trước."})
        key = KEY_PREFIX + secrets.token_urlsafe(32)
        record = LeadApiKey.objects.create(
            tenant=tenant,
            name=serializer.validated_data["name"],
            prefix=key[:10],
            key_hash=hash_key(key),
        )
        log_action("lead_api_key.created", obj=record, request=request, changes={})
        # The only time the key itself leaves the server.
        return Response({**LeadApiKeySerializer(record).data, "key": key}, status=201)


class LeadApiKeyDetailView(APIView):
    permission_classes = [IsTenantMember, RolePermission]
    write_role = "owner"

    @extend_schema(responses={204: None})
    def delete(self, request, pk: int):
        record = (
            LeadApiKey.objects.for_tenant(get_request_tenant(request))
            .filter(pk=pk, revoked_at__isnull=True)
            .first()
        )
        if record is None:
            raise NotFound()
        record.revoked_at = timezone.now()
        record.save(update_fields=["revoked_at", "updated_at"])
        log_action("lead_api_key.revoked", obj=record, request=request, changes={})
        return Response(status=204)


# --- The customer's tools read their leads (API key, no login) -----------------------------


class ExternalLeadSerializer(serializers.ModelSerializer):
    class Meta:
        model = CRSLead
        fields = [
            "id",
            "phone",
            "full_name",
            "company",
            "role",
            "need_group",
            "field",
            "scale",
            "problem",
            "summary",
            "call_now",
            "source",
            "captured_at",
            "data_origin",
        ]


class ExternalLeadDetailSerializer(ExternalLeadSerializer):
    class Meta(ExternalLeadSerializer.Meta):
        fields = [*ExternalLeadSerializer.Meta.fields, "transcript"]


class _ApiKeyView(APIView):
    """Authenticated by a ``LeadApiKey`` only: the key opens these two reads and nothing else."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "lead_api"

    def tenant(self, request):
        header = request.headers.get("Authorization", "")
        key = header[7:] if header.lower().startswith("bearer ") else ""
        key = (key or request.headers.get("X-API-Key", "")).strip()
        record = (
            LeadApiKey.objects.select_related("tenant")
            .filter(key_hash=hash_key(key), revoked_at__isnull=True)
            .first()
            if key.startswith(KEY_PREFIX)
            else None
        )
        if record is None or not record.tenant.is_active:
            raise AuthenticationFailed("Khóa API không đúng hoặc đã bị thu hồi.")
        now = timezone.now()
        if record.last_used_at is None or record.last_used_at.date() != now.date():
            log_action("lead_api_key.used", obj=record, request=request, changes={})
        LeadApiKey.objects.filter(pk=record.pk).update(last_used_at=now)
        return record.tenant

    def leads(self, request):
        origin = request.query_params.get("data_origin") or DataOrigin.REAL
        return CRSLead.objects.for_tenant(self.tenant(request)).filter(data_origin=origin)


def _int_param(request, name: str, default: int) -> int:
    raw = request.query_params.get(name, "")
    if not raw:
        return default
    if not raw.isdigit() or len(raw) > 12:
        raise ValidationError({name: "Phải là số nguyên không âm."})
    return int(raw)


class ExternalLeadListView(_ApiKeyView):
    """``GET /api/v1/leads/?after_id=&since=&limit=`` — oldest first, for polling."""

    @extend_schema(operation_id="v1_leads_list", responses=OpenApiTypes.OBJECT)
    def get(self, request):
        leads = self.leads(request)
        after = _int_param(request, "after_id", 0)
        limit = min(max(_int_param(request, "limit", 50), 1), 100)
        leads = leads.filter(id__gt=after).order_by("id")
        since = request.query_params.get("since", "")
        if since:
            try:
                moment = parse_datetime(since)
            except ValueError:
                moment = None
            if moment is None:
                raise ValidationError({"since": "Dùng dạng 2026-12-31T08:00:00+07:00."})
            if timezone.is_naive(moment):
                moment = timezone.make_aware(moment)
            leads = leads.filter(captured_at__gte=moment)
        rows = list(leads[:limit])
        return Response(
            {
                "results": ExternalLeadSerializer(rows, many=True).data,
                "next_after_id": rows[-1].id if rows else after,
            }
        )


class ExternalLeadDetailView(_ApiKeyView):
    """``GET /api/v1/leads/<id>/`` — one lead with the chat transcript."""

    @extend_schema(operation_id="v1_leads_retrieve", responses=ExternalLeadDetailSerializer)
    def get(self, request, pk: int):
        lead = self.leads(request).filter(pk=pk).first()
        if lead is None:
            raise NotFound()
        return Response(ExternalLeadDetailSerializer(lead).data)
