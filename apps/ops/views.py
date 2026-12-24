"""API of the health page, urgent alerts, plan quota and the 5-step setup (V6.0 GĐ4)."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.rbac import IsTenantMember, RolePermission
from apps.accounts.visibility import visible_to
from common.audit import log_action
from common.limits import PAID_TIERS, TIER_DISPLAY, feature_state, get_limits
from common.tenancy import get_request_tenant

from . import health, templates_industry
from .models import AlertSettings, UrgentAlert

QUOTA_NUDGE_PCT = 80


class HealthView(APIView):
    """Sức khỏe hệ thống: channels, failed sends 24h, connector, machines, last backup."""

    permission_classes = [IsTenantMember, RolePermission]
    read_role = "admin"

    @extend_schema(tags=["ops"], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        tenant = get_request_tenant(request)
        return Response(health.report(tenant, staff=bool(request.user.is_staff)))


class AlertSettingsSerializer(serializers.ModelSerializer):
    target = serializers.SerializerMethodField()

    class Meta:
        model = AlertSettings
        fields = [
            "notify_channel",
            "notify_zalo_user_id",
            "zalo_enabled",
            "on_human_needed",
            "on_channel_down",
            "on_hot_lead",
            "daily_zalo_cap",
            "target",
        ]

    def get_target(self, obj) -> dict:
        from .alerts import zalo_target

        channel, user_id = zalo_target(obj.tenant)
        own = bool(obj.notify_channel_id and obj.notify_zalo_user_id)
        return {
            "configured": channel is not None,
            "channel_name": channel.name if channel else "",
            "from_crs": channel is not None and not own,
            "user_id_set": bool(user_id),
        }

    def validate_notify_channel(self, channel):
        tenant = self.context["tenant"]
        if channel is not None and channel.tenant_id != tenant.pk:
            raise serializers.ValidationError("Kênh không thuộc tài khoản này.")
        return channel

    def validate_daily_zalo_cap(self, value):
        if not 1 <= value <= 100:
            raise serializers.ValidationError("Từ 1 đến 100 tin mỗi ngày.")
        return value


class AlertSettingsView(APIView):
    permission_classes = [IsTenantMember, RolePermission]
    read_role = "admin"
    write_role = "owner"

    @extend_schema(tags=["ops"], responses=AlertSettingsSerializer)
    def get(self, request):
        tenant = get_request_tenant(request)
        obj = AlertSettings.for_tenant(tenant)
        return Response(AlertSettingsSerializer(obj, context={"tenant": tenant}).data)

    @extend_schema(tags=["ops"], request=AlertSettingsSerializer, responses=AlertSettingsSerializer)
    def patch(self, request):
        tenant = get_request_tenant(request)
        obj = AlertSettings.for_tenant(tenant)
        serializer = AlertSettingsSerializer(
            obj, data=request.data, partial=True, context={"tenant": tenant}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        changes = {
            k: (v.pk if hasattr(v, "pk") else v) for k, v in serializer.validated_data.items()
        }
        log_action("ops.alert_settings_updated", obj=obj, changes=changes, request=request)
        return Response(AlertSettingsSerializer(obj, context={"tenant": tenant}).data)


class AlertTestView(APIView):
    """Send one test alert now (owner), to check the Zalo + browser path."""

    permission_classes = [IsTenantMember, RolePermission]
    write_role = "owner"

    @extend_schema(tags=["ops"], request=None, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        from django.utils import timezone

        from .alerts import raise_alert

        tenant = get_request_tenant(request)
        alert = raise_alert(
            tenant,
            UrgentAlert.Kind.HUMAN_NEEDED,
            f"test:{timezone.now():%Y%m%d%H%M%S}",
            "Thử cảnh báo khẩn",
            "Nếu anh/chị đọc được tin này thì cảnh báo đã hoạt động.",
            "#/health",
        )
        if alert is None:
            return Response({"detail": "Cảnh báo “Khách cần người” đang tắt."}, status=400)
        return Response({"id": alert.pk, "detail": "Đã gửi cảnh báo thử."})


class AlertListView(APIView):
    permission_classes = [IsTenantMember, RolePermission]
    read_role = "team_lead"

    @extend_schema(tags=["ops"], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        tenant = get_request_tenant(request)
        try:
            page = max(1, int(request.query_params.get("page", 1)))
        except ValueError:
            page = 1
        size = 20
        qs = visible_to(request.user, UrgentAlert.objects.for_tenant(tenant))
        qs = qs.order_by("-created_at", "-id")
        kind = request.query_params.get("kind")
        if kind in UrgentAlert.Kind.values:
            qs = qs.filter(kind=kind)
        rows = list(qs[(page - 1) * size : page * size + 1])
        return Response(
            {
                "results": [
                    {
                        "id": a.pk,
                        "kind": a.kind,
                        "title": a.title,
                        "body": a.body,
                        "href": a.href,
                        "zalo_status": a.zalo_status,
                        "at": a.created_at.isoformat(),
                    }
                    for a in rows[:size]
                ],
                "next": f"/api/ops/alerts/?page={page + 1}" + (f"&kind={kind}" if kind else "")
                if len(rows) > size
                else None,
            }
        )


def _quota_level(pct) -> str:
    if pct is None or pct < QUOTA_NUDGE_PCT:
        return "ok"
    return "bad" if pct >= 100 else "warn"


def quota(tenant) -> dict:
    from apps.channels.models import Channel
    from apps.contacts.models import Contact
    from apps.groups.models import GroupStatus, ZaloGroup
    from apps.groups.services import max_active_groups

    limits = get_limits(tenant)
    usage = {
        "channels": Channel.objects.for_tenant(tenant).alive().count(),
        "users": get_user_model().objects.filter(tenant=tenant, is_active=True).count(),
        "contacts": Contact.objects.for_tenant(tenant).count(),
        "groups": ZaloGroup.objects.for_tenant(tenant).filter(status=GroupStatus.ACTIVE).count(),
    }
    caps = {
        "channels": limits.get("max_channels"),
        "users": limits.get("max_users"),
        "contacts": limits.get("max_contacts"),
        "groups": max_active_groups(tenant),
    }
    names = {
        "channels": "Kênh Zalo",
        "users": "Người dùng",
        "contacts": "Liên hệ",
        "groups": "Nhóm Zalo bật",
    }
    items = []
    for key, used in usage.items():
        cap = caps[key]
        pct = None if not cap else min(100, round(100 * used / cap))
        items.append(
            {
                "key": key,
                "name": names[key],
                "used": used,
                "limit": cap,
                "pct": pct,
                "level": _quota_level(pct),
            }
        )
    tier = tenant.subscription_tier
    near = [i for i in items if i["pct"] is not None and i["pct"] >= QUOTA_NUDGE_PCT]
    upgrade_to = {"basic": "pro", "pro": "enterprise"}.get(tier)
    return {
        "tier": tier,
        "tier_name": TIER_DISPLAY.get(tier, tier),
        "items": items,
        "features": feature_state(tenant),
        "nudge": bool(near and upgrade_to),
        "nudge_text": (
            f"Bạn đã dùng {near[0]['pct']}% hạn mức {near[0]['name']} của gói "
            f"{TIER_DISPLAY.get(tier, tier)}. Nâng cấp lên {TIER_DISPLAY[upgrade_to]} để thêm."
            if near and upgrade_to
            else ""
        ),
        "upgrade_to": upgrade_to if upgrade_to in PAID_TIERS else None,
    }


class QuotaView(APIView):
    permission_classes = [IsTenantMember]

    @extend_schema(tags=["ops"], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response(quota(get_request_tenant(request)))


# --- 5-step setup ----------------------------------------------------------------------------


def onboarding_state(tenant) -> dict:
    from apps.ai_engine.models import AIReplyLog, OwnerProfile
    from apps.channels.models import Channel

    from .alerts import zalo_target

    saved = (tenant.settings or {}).get("onboarding") or {}
    profile = OwnerProfile.objects.filter(tenant=tenant).first()
    channel_ok = (
        Channel.objects.for_tenant(tenant).alive().filter(status=Channel.Status.ACTIVE).exists()
    )
    steps = [
        {"id": "industry", "label": "Chọn ngành nghề", "done": bool(saved.get("industry"))},
        {
            "id": "profile",
            "label": "Giới thiệu bạn và trợ lý",
            "done": bool(profile and profile.owner_name and profile.occupation),
        },
        {"id": "channel", "label": "Kết nối tài khoản Zalo", "done": channel_ok},
        {
            "id": "alerts",
            "label": "Nhận cảnh báo khẩn",
            "done": bool(saved.get("alerts")) or zalo_target(tenant)[0] is not None,
        },
        {
            "id": "try",
            "label": "Thử trợ lý trả lời",
            "done": bool(saved.get("tried")) or AIReplyLog.objects.filter(tenant=tenant).exists(),
        },
    ]
    return {
        "steps": steps,
        "done": sum(s["done"] for s in steps),
        "all_done": all(s["done"] for s in steps),
        "dismissed": bool(saved.get("dismissed")),
        "industry": saved.get("industry") or "",
        "templates": templates_industry.catalog(),
    }


class OnboardingSerializer(serializers.Serializer):
    mark = serializers.ChoiceField(choices=["alerts", "tried", "dismissed", "reopen"])


class OnboardingView(APIView):
    permission_classes = [IsTenantMember, RolePermission]
    read_role = "viewer"
    write_role = "admin"

    @extend_schema(tags=["ops"], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response(onboarding_state(get_request_tenant(request)))

    @extend_schema(tags=["ops"], request=OnboardingSerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        serializer = OnboardingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant = get_request_tenant(request)
        mark = serializer.validated_data["mark"]
        _save_onboarding(tenant, **({"dismissed": False} if mark == "reopen" else {mark: True}))
        return Response(onboarding_state(tenant))


def _save_onboarding(tenant, **changes):
    settings = dict(tenant.settings or {})
    onboarding = dict(settings.get("onboarding") or {})
    onboarding.update(changes)
    settings["onboarding"] = onboarding
    tenant.settings = settings
    tenant.save(update_fields=["settings", "updated_at"])


class TemplateSerializer(serializers.Serializer):
    industry = serializers.ChoiceField(choices=list(templates_industry.TEMPLATES))
    overwrite = serializers.BooleanField(default=False)


class ApplyTemplateView(APIView):
    permission_classes = [IsTenantMember, RolePermission]
    write_role = "owner"

    @extend_schema(tags=["ops"], request=TemplateSerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        serializer = TemplateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant = get_request_tenant(request)
        code = serializer.validated_data["industry"]
        result = templates_industry.apply(
            tenant, code, overwrite=serializer.validated_data["overwrite"]
        )
        _save_onboarding(tenant, industry=code)
        log_action(
            "ops.industry_template_applied",
            tenant=tenant,
            request=request,
            changes={"industry": code, **result},
        )
        return Response({**result, "state": onboarding_state(tenant)})


class PlatformHealthView(APIView):
    """Operator: the shared service (connector, machines, backup, worker) and every tenant's
    channel problems, for platform staff only."""

    permission_classes = [IsAdminUser]

    @extend_schema(tags=["ops"], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        from apps.accounts.models import Tenant

        tenants = []
        for tenant in Tenant.objects.filter(is_active=True).order_by("name"):
            rows = health.channel_rows(tenant, probe_sidecar=False)
            bad = [r for r in rows if r["level"] == "bad"]
            fails = health.failures(tenant)["failed"]
            if bad or fails:
                tenants.append(
                    {
                        "id": tenant.pk,
                        "name": tenant.name,
                        "slug": tenant.slug,
                        # Đợt A: "since" lets the operator screen say when it started.
                        "channels_down": [
                            {
                                "id": r["id"],
                                "name": r["name"],
                                "problem": r["problem"],
                                "since": r["since"],
                            }
                            for r in bad
                        ],
                        "failed_24h": fails,
                    }
                )
        mach = health.machines()
        back = health.backup()
        side = health.sidecar()
        return Response(
            {
                "level": health.worst(
                    [mach["level"], back["level"], side["level"]]
                    + ["bad" for t in tenants if t["channels_down"]]
                ),
                "sidecar": side,
                "machines": mach,
                "backup": back,
                "tenants": tenants,
            }
        )


class TenantMonitorView(APIView):
    """Operator: one row per tenant (plan use, channel problems, failed replies, last activity),
    sorted so the tenants that need attention come first. Platform staff only."""

    permission_classes = [IsAdminUser]

    @extend_schema(tags=["ops"], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        from datetime import timedelta

        from django.db.models import Count, Max
        from django.utils import timezone

        from apps.accounts.models import Tenant
        from apps.channels.models import Channel
        from apps.contacts.models import Contact
        from apps.conversations.models import Message

        User = get_user_model()

        now = timezone.now()
        week = now - timedelta(days=7)
        users = dict(
            User.objects.exclude(tenant=None)
            .values_list("tenant_id")
            .annotate(n=Count("id"))
            .values_list("tenant_id", "n")
        )
        channels = dict(
            Channel.objects.alive()
            .values_list("tenant_id")
            .annotate(n=Count("id"))
            .values_list("tenant_id", "n")
        )
        contacts = dict(
            Contact.objects.values_list("tenant_id")
            .annotate(n=Count("id"))
            .values_list("tenant_id", "n")
        )
        last_msg = dict(
            Message.objects.values_list("tenant_id")
            .annotate(last=Max("created_at"))
            .values_list("tenant_id", "last")
        )
        msgs_7d = dict(
            Message.objects.filter(created_at__gte=week)
            .values_list("tenant_id")
            .annotate(n=Count("id"))
            .values_list("tenant_id", "n")
        )
        order = {"bad": 0, "warn": 1, "idle": 2, "ok": 3, "off": 4}
        rows = []
        for tenant in Tenant.objects.order_by("name"):
            limits = get_limits(tenant)
            use = {
                "channels": channels.get(tenant.pk, 0),
                "users": users.get(tenant.pk, 0),
                "contacts": contacts.get(tenant.pk, 0),
            }
            limit_map = {
                "channels": "max_channels",
                "users": "max_users",
                "contacts": "max_contacts",
            }
            pcts = [
                round(use[k] * 100 / limits[limit_map[k]])
                for k in use
                if isinstance(limits.get(limit_map[k]), int) and limits[limit_map[k]] > 0
            ]
            quota_pct = max(pcts) if pcts else 0
            down, failed = [], 0
            if tenant.is_active:
                down = [
                    r["name"]
                    for r in health.channel_rows(tenant, probe_sidecar=False)
                    if r["level"] == "bad"
                ]
                failed = health.failures(tenant)["failed"]
            last = last_msg.get(tenant.pk)
            if not tenant.is_active:
                level, reason = "off", "Đã vô hiệu hóa"
            elif down:
                level, reason = "bad", "Kênh hỏng: " + ", ".join(down)
            elif failed:
                level, reason = "warn", f"{failed} tin AI gửi lỗi trong 24 giờ"
            elif quota_pct >= QUOTA_NUDGE_PCT:
                level, reason = "warn", f"Đã dùng {quota_pct}% hạn mức gói"
            elif last is None or last < now - timedelta(days=7):
                level, reason = "idle", "Không có tin nhắn 7 ngày qua"
            else:
                level, reason = "ok", "Hoạt động bình thường"
            signup = (tenant.settings or {}).get("signup") or {}
            rows.append(
                {
                    "id": tenant.pk,
                    "name": tenant.name,
                    "slug": tenant.slug,
                    "tier": tenant.subscription_tier,
                    "requested_tier": signup.get("requested_tier"),
                    "is_active": tenant.is_active,
                    "level": level,
                    "reason": reason,
                    "usage": use,
                    "limits": {k: limits.get(limit_map[k]) for k in use},
                    "quota_pct": quota_pct,
                    "channels_down": down,
                    "failed_24h": failed,
                    "messages_7d": msgs_7d.get(tenant.pk, 0),
                    "last_message_at": last.isoformat() if last else None,
                }
            )
        rows.sort(key=lambda r: (order[r["level"]], r["name"].lower()))
        summary = {"total": len(rows)}
        for lv in order:
            summary[lv] = sum(1 for r in rows if r["level"] == lv)
        summary["upgrade_requests"] = sum(1 for r in rows if r["requested_tier"])
        return Response({"summary": summary, "results": rows})
