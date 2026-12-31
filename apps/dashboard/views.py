import csv
import hashlib
import io
from functools import lru_cache

from django.conf import settings
from django.contrib.staticfiles import finders
from django.http import HttpResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.rbac import IsTenantMember, RolePermission, role_at_least
from apps.billing.platform import affiliate_enabled, free_days, trial_days
from apps.billing.services import sepay_available
from common.audit import log_action
from common.limits import TIER_DISPLAY, feature_state, format_vnd, has_feature, plan_catalog
from common.tenancy import get_request_tenant

from . import analytics, prefs
from .notifications import TICKET_MAX_AGE_SECONDS, make_ticket

STAT_FIELDS = [
    "channels",
    "channels_active",
    "channels_restricted",
    "contacts",
    "contacts_with_consent",
    "conversations",
    "conversations_taken_over",
    "pending_approvals",
    "pending_escalations",
    "my_pending_approvals",
    "pending_owner_sends",
    "pending_group_drafts",
    "messages_in_today",
    "messages_out_today",
    "ai_auto_sent_today",
    "hot_leads_open",
    "conversations_assigned",
]


class StatsView(APIView):
    permission_classes = [IsTenantMember]

    @extend_schema(
        tags=["dashboard"],
        responses=inline_serializer(
            "DashboardStats",
            {
                **{name: serializers.IntegerField() for name in STAT_FIELDS},
                "emergency_stop": serializers.BooleanField(),
            },
        ),
    )
    def get(self, request):
        return Response(analytics.overview(get_request_tenant(request), request.user))


class PreferencesView(APIView):
    """Display preferences of the tenant. Anyone reads; owner/admin change (audited)."""

    permission_classes = [IsTenantMember, RolePermission]
    read_role = "viewer"
    write_role = "admin"

    @extend_schema(tags=["dashboard"], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response({"show_demo": prefs.show_demo(get_request_tenant(request))})

    @extend_schema(tags=["dashboard"], request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    def patch(self, request):
        tenant = get_request_tenant(request)
        value = request.data.get("show_demo")
        if not isinstance(value, bool):
            return Response({"show_demo": "Giá trị phải là true hoặc false."}, status=400)
        prefs.set_show_demo(tenant, value)
        log_action(
            "dashboard.show_demo", tenant=tenant, request=request, changes={"show_demo": value}
        )
        return Response({"show_demo": value})


class AnalyticsView(APIView):
    permission_classes = [IsTenantMember]

    @extend_schema(
        tags=["dashboard"],
        parameters=[OpenApiParameter("days", int, description="1–90, mặc định 7")],
        responses=OpenApiTypes.OBJECT,
    )
    def get(self, request):
        try:
            days = int(request.query_params.get("days", 7))
        except ValueError:
            days = 7
        data = analytics.analytics(get_request_tenant(request), days)
        if not role_at_least(request.user.role, "team_lead"):
            # "Hôm nay" needs the 7-day chart for everyone; colleagues' performance and the
            # per-channel detail belong to "Thống kê", which starts at team lead.
            data["staff_stats"] = []
            data["channel_stats"] = []
        return Response(data)


class ActivityView(APIView):
    permission_classes = [IsTenantMember]

    @extend_schema(
        tags=["dashboard"],
        parameters=[OpenApiParameter("limit", int, description="1–100, mặc định 30")],
        responses=OpenApiTypes.OBJECT,
    )
    def get(self, request):
        try:
            limit = int(request.query_params.get("limit", 30))
        except ValueError:
            limit = 30
        return Response({"results": analytics.activity(get_request_tenant(request), limit)})


class AnalyticsExportView(APIView):
    """Download daily analytics as CSV (admin+)."""

    permission_classes = [IsTenantMember, RolePermission]
    read_role = "admin"

    @extend_schema(responses={200: OpenApiTypes.BINARY})
    def get(self, request):
        try:
            days = max(1, min(int(request.query_params.get("days", 30)), 90))
        except ValueError:
            days = 30
        tenant = get_request_tenant(request)
        if not has_feature(tenant, "analytics_export"):
            info = feature_state(tenant)["analytics_export"]
            return Response({"detail": info["hint"], "code": "plan_required"}, status=403)
        data = analytics.analytics(tenant, days)
        n = len(data["days"])
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(
            [
                "date",
                "inbound",
                "ai_sent",
                "approved_sent",
                "conversations_created",
                "hot_leads",
            ]
        )
        zero = [0] * n
        for i, day in enumerate(data["days"]):
            w.writerow(
                [
                    day,
                    data["messages"]["inbound"][i],
                    data["messages"]["ai_sent"][i],
                    data["messages"]["approved_sent"][i],
                    data.get("conversations", {}).get("created", zero)[i],
                    data.get("hot_leads", {}).get("hot_leads", zero)[i],
                ]
            )
        resp = HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="analytics-{days}d.csv"'
        return resp


class NotificationTicketView(APIView):
    permission_classes = [IsTenantMember]

    @extend_schema(
        tags=["dashboard"],
        request=None,
        responses=inline_serializer(
            "NotificationTicket",
            {
                "ticket": serializers.CharField(),
                "ws_path": serializers.CharField(),
                "expires_in": serializers.IntegerField(),
            },
        ),
    )
    def post(self, request):
        return Response(
            {
                "ticket": make_ticket(request.user),
                "ws_path": "/ws/notifications/",
                "expires_in": TICKET_MAX_AGE_SECONDS,
            }
        )


# The UI is a static single page that talks to the JWT API; no data is rendered server-side.
UI_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data: blob: https:; media-src 'self' blob:; "
    "connect-src 'self' ws: wss:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


# Page scripts, in load order: shared core first, app.js (routes + start) last. They are
# classic scripts, so top-level names are shared without a build step.
UI_PAGES = (
    "core",
    "dashboard",
    "work",
    "approvals",
    "conversations",
    "owner-sends",
    "contacts",
    "customers",
    "lead-delivery",
    "channels",
    "groups",
    "analytics",
    "settings",
    "affiliate",
    "operator-money",
    "operator-plans",
    "ai-settings",
    "account",
    "plan",
    "operator",
    "kpi",
    "staff",
    "health",
    "start",
    "glossary",
    "knowledge",
    "public",
)
UI_SCRIPTS = tuple(f"dashboard/js/{name}.js" for name in UI_PAGES) + ("dashboard/app.js",)
# Icons are part of the version too, so replacing a picture changes every icon URL.
UI_ICONS = (
    "dashboard/manifest.webmanifest",
    "dashboard/icons/zalova-head-32.png",
    "dashboard/icons/zalova-head-64.png",
    "dashboard/icons/zalova-apple-touch-180.png",
)
UI_ASSETS = UI_SCRIPTS + ("dashboard/app.css",) + UI_ICONS


@lru_cache(maxsize=1)
def asset_version():
    """Short content hash of the UI assets, appended to their URLs so that a browser
    fetches the new files after every update instead of reusing a cached old copy."""
    digest = hashlib.sha256()
    for name in UI_ASSETS:
        path = finders.find(name)
        if path:
            with open(path, "rb") as fh:
                digest.update(fh.read())
    return digest.hexdigest()[:12]


@never_cache
def app_shell(request, path=""):
    response = render(
        request,
        "dashboard/app.html",
        {
            "asset_version": asset_version(),
            "ui_scripts": UI_SCRIPTS,
            "product_name": settings.PRODUCT_NAME,
        },
    )
    response["Content-Security-Policy"] = UI_CSP
    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "same-origin"
    return response


LANDING_CSP = (
    "default-src 'self'; script-src 'none'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


def _public_page(request, template: str, **extra):
    """A page without login or script: landing, terms, privacy."""
    context = {
        "asset_version": asset_version(),
        "product_name": settings.PRODUCT_NAME,
        "company_name": settings.COMPANY_NAME,
        "company_address": settings.COMPANY_ADDRESS,
        "support_email": settings.SUPPORT_EMAIL,
        "support_phone": settings.SUPPORT_PHONE,
        "trial_days": trial_days(),
        "free_days": free_days(),
        "affiliate_enabled": affiliate_enabled(),
        "affiliate_cookie_days": settings.AFFILIATE_COOKIE_DAYS,
        "trial_tier": settings.SIGNUP_TRIAL_TIER,
        "trial_tier_name": TIER_DISPLAY[settings.SIGNUP_TRIAL_TIER],
        **extra,
    }
    response = render(request, f"dashboard/{template}", context)
    response["Content-Security-Policy"] = LANDING_CSP
    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "same-origin"
    return response


def _plan_deals(plan: dict) -> str:
    """Longer periods that cost less than paying month by month."""
    return " · ".join(
        f"{months} tháng {format_vnd(total)}"
        for months, total in plan["month_prices"].items()
        if int(months) > 1 and total < plan["price_vnd"] * int(months)
    )


def _plan_lines(plan: dict) -> list[str]:
    limits, groups = plan["limits"], plan["compare"]["max_groups"]
    lines = [
        f"{limits['max_channels']} kênh Zalo",
        f"{limits['max_users']} người dùng",
        f"{limits['max_contacts']:,} liên hệ".replace(",", "."),
        "Không giới hạn nhóm Zalo" if groups is None else f"{groups} nhóm Zalo bật trợ lý",
    ]
    if plan["compare"]["analytics_export"]:
        lines.append("Xuất báo cáo CSV")
    return lines + plan["features"]


@never_cache
def landing(request):
    plans = [
        {
            **plan,
            "price_text": format_vnd(plan["price_vnd"]),
            "lines": _plan_lines(plan),
            "deals": _plan_deals(plan),
        }
        for plan in plan_catalog()
    ]
    return _public_page(
        request, "landing.html", plans=plans, signup_enabled=settings.SELF_SIGNUP_ENABLED
    )


@never_cache
def terms(request):
    return _public_page(request, "terms.html", approved=settings.LEGAL_PAGES_APPROVED)


@never_cache
def privacy(request):
    # Which payment channels the page must name: it used to mention OnePay only, while real
    # customers were already paying by SePay bank transfer (fixed 29/12).
    return _public_page(
        request,
        "privacy.html",
        approved=settings.LEGAL_PAGES_APPROVED,
        payment_onepay=settings.BILLING_ENABLED and settings.ONEPAY_MODE == "live",
        payment_sepay=sepay_available(None)[0],
    )


class OnboardingView(APIView):
    """Return onboarding checklist status for the current tenant."""

    permission_classes = [IsTenantMember]

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        from apps.channels.models import Channel
        from apps.contacts.models import Contact
        from apps.conversations.models import Conversation

        tenant = get_request_tenant(request)
        has_channel = Channel.objects.for_tenant(tenant).alive().exists()
        has_contact = Contact.objects.for_tenant(tenant).exists()
        has_conversation = Conversation.objects.filter(channel__tenant=tenant).exists()
        has_staff = tenant.users.filter(role__in=["staff", "team_lead", "admin"]).exists()
        return Response(
            {
                "steps": [
                    {"id": "channel", "label": "Kết nối kênh Zalo", "done": has_channel},
                    {"id": "contact", "label": "Nhập danh sách liên hệ", "done": has_contact},
                    {
                        "id": "conversation",
                        "label": "Nhận hội thoại đầu tiên",
                        "done": has_conversation,
                    },  # noqa: E501
                    {"id": "staff", "label": "Mời nhân viên vào hệ thống", "done": has_staff},
                ],
                "all_done": all([has_channel, has_contact, has_conversation, has_staff]),
            }
        )
