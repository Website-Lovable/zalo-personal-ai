from django.conf import settings
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path
from django.views.decorators.cache import never_cache
from django.views.generic import RedirectView
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter

from apps.accounts.urls import auth_urlpatterns
from apps.ai_engine.views import (
    AIControlView,
    AIReplyLogViewSet,
    AISkillsView,
    CommunicationStyleView,
    EmergencyStopView,
    OperatorAISkillsView,
    OwnerProfileView,
    PreviewView,
    ResumeView,
    TenantLLMConfigView,
    TestLLMConnectionView,
)
from apps.channels.providers.personal_unofficial.api import PersonalChannelViewSet  # personal
from apps.channels.views import ChannelViewSet
from apps.channels.webhooks import (
    ZaloBotWebhookView,
    ZaloOAWebhookView,
    oa_oauth_callback,
    zalo_site_verification,
)
from apps.contacts.views import ContactGroupViewSet, ContactViewSet
from apps.conversations.views import ConversationViewSet, PendingOwnerSendViewSet
from apps.dashboard.customers import (
    DesignImageViewSet,
    LeadViewSet,
    SearchView,
    SongViewSet,
    ValueView,
)
from apps.dashboard.views import (
    ActivityView,
    AnalyticsExportView,
    AnalyticsView,
    NotificationTicketView,
    OnboardingView,
    PreferencesView,
    StatsView,
    app_shell,
    landing,
    privacy,
    terms,
)
from apps.gifts.views import GiftProgrammeView, weekly_approval
from apps.groups.views import GroupReplyDraftViewSet, ZaloGroupViewSet
from apps.integrations.aiva.views import (
    ExchangeLogViewSet,
    IntegrationStatusView,
    LiveActionView,
    LiveStatusView,
    OutboxViewSet,
)
from apps.integrations.crs.api import (
    ExternalLeadDetailView,
    ExternalLeadListView,
    LeadApiKeyDetailView,
    LeadApiKeyListView,
    LeadDeliveryTestView,
    LeadDeliveryView,
)
from apps.knowledge.views import (
    KnowledgeDocViewSet,
    KnowledgeSourceViewSet,
    KnowledgeSummaryView,
)
from apps.memory.views import LongTermMemoryViewSet
from apps.permissions.views import ApprovalViewSet, PermissionRuleViewSet
from common import observability

router = DefaultRouter()
router.register("channels", ChannelViewSet, basename="channel")
router.register("contacts", ContactViewSet, basename="contact")
router.register("contact-groups", ContactGroupViewSet, basename="contact-group")
router.register("conversations", ConversationViewSet, basename="conversation")
router.register("owner-sends", PendingOwnerSendViewSet, basename="owner-send")
router.register("permissions/rules", PermissionRuleViewSet, basename="permission-rule")
router.register("approvals", ApprovalViewSet, basename="approval")
router.register("memories", LongTermMemoryViewSet, basename="memory")
router.register("ai/runs", AIReplyLogViewSet, basename="ai-run")
router.register("integrations/aiva/outbox", OutboxViewSet, basename="aiva-outbox")
router.register("integrations/aiva/exchanges", ExchangeLogViewSet, basename="aiva-exchange")
# Personal Zalo (isolated, flag-gated). Remove with apps/channels/providers/personal_unofficial.
router.register("personal-channels", PersonalChannelViewSet, basename="personal-channel")
router.register("groups", ZaloGroupViewSet, basename="zalo-group")
router.register("group-drafts", GroupReplyDraftViewSet, basename="group-draft")
# V6.0 phase 3: customers & value
router.register("leads", LeadViewSet, basename="lead")
router.register("library/images", DesignImageViewSet, basename="library-image")
router.register("library/songs", SongViewSet, basename="library-song")
# Kho tri thức riêng của từng khách (nguồn Drive/Notion/blog hoặc file họ tải lên).
router.register("knowledge/sources", KnowledgeSourceViewSet, basename="knowledge-source")
router.register("knowledge/docs", KnowledgeDocViewSet, basename="knowledge-doc")
router.register("knowledge/summary", KnowledgeSummaryView, basename="knowledge-summary")


def healthz(request):
    return JsonResponse({"status": "ok"})


@never_cache
def cluster_status(request):
    """Which machine is active (two-machine mode). Read by the local sidecar and tunnel."""
    from common import cluster

    leader = cluster.is_leader()
    body = {"cluster": cluster.enabled(), "node": cluster.node_name(), "leader": leader}
    if cluster.enabled():
        try:
            body["active_node"] = cluster.current_leader()["holder"]
        except Exception:  # noqa: BLE001 - database down: leader is already False
            body["active_node"] = ""
    # Plain marker line for shell clients (deploy/tunnel/run.sh) that cannot parse JSON.
    response = JsonResponse(body)
    response["X-Cluster-Leader"] = "yes" if leader else "no"
    return response


urlpatterns = [
    path("healthz/", healthz, name="healthz"),
    path("readyz/", observability.readyz, name="readyz"),
    path("cluster/status/", cluster_status, name="cluster-status"),
    path("metrics/", observability.metrics, name="metrics"),
    path(settings.ADMIN_URL, admin.site.urls),
    # Called by Zalo (public; authenticity is checked per request)
    path("webhooks/zalo-oa/", ZaloOAWebhookView.as_view(), name="webhook-zalo-oa"),
    path(
        "webhooks/zalo-oa/<uuid:key>/",
        ZaloOAWebhookView.as_view(),
        name="webhook-zalo-oa-channel",
    ),
    path("webhooks/zalo-bot/<uuid:key>/", ZaloBotWebhookView.as_view(), name="webhook-zalo-bot"),
    path("", include("apps.channels.providers.personal_unofficial.urls")),  # personal Zalo
    path("oauth/zalo-oa/callback/", oa_oauth_callback, name="oauth-zalo-oa-callback"),
    path("zalo_verifier<str:code>.html", zalo_site_verification, name="zalo-site-verification"),
    path("api/auth/", include(auth_urlpatterns)),
    path("api/billing/", include("apps.billing.urls")),
    path("api/affiliate/", include("apps.affiliate.urls")),
    path("api/kpi/", include("apps.kpi.urls")),
    path("api/ops/", include("apps.ops.urls")),
    path("api/ai/profile/", OwnerProfileView.as_view(), name="ai-profile"),
    path("api/ai/style/", CommunicationStyleView.as_view(), name="ai-style"),
    path("api/ai/control/", AIControlView.as_view(), name="ai-control"),
    path("api/ai/emergency-stop/", EmergencyStopView.as_view(), name="ai-emergency-stop"),
    path("api/ai/resume/", ResumeView.as_view(), name="ai-resume"),
    path("api/ai/preview/", PreviewView.as_view(), name="ai-preview"),
    path("api/ai/skills/", AISkillsView.as_view(), name="ai-skills"),
    path("api/ai/llm-config/", TenantLLMConfigView.as_view(), name="ai-llm-config"),
    path("api/ai/llm-config/test/", TestLLMConnectionView.as_view(), name="ai-llm-config-test"),
    path(
        "api/operator/tenants/<int:pk>/skills/",
        OperatorAISkillsView.as_view(),
        name="operator-tenant-skills",
    ),
    path("landing/", landing, name="landing"),
    path("dieu-khoan/", terms, name="terms"),
    path("bao-mat/", privacy, name="privacy"),
    path("api/dashboard/onboarding/", OnboardingView.as_view(), name="dashboard-onboarding"),
    path("api/dashboard/preferences/", PreferencesView.as_view(), name="dashboard-preferences"),
    path("api/dashboard/stats/", StatsView.as_view(), name="dashboard-stats"),
    path("api/dashboard/analytics/", AnalyticsView.as_view(), name="dashboard-analytics"),
    path(
        "api/dashboard/analytics/export/",
        AnalyticsExportView.as_view(),
        name="dashboard-analytics-export",
    ),
    path("api/dashboard/activity/", ActivityView.as_view(), name="dashboard-activity"),
    path("api/dashboard/value/", ValueView.as_view(), name="dashboard-value"),
    path("api/search/", SearchView.as_view(), name="search"),
    path("api/notifications/ticket/", NotificationTicketView.as_view(), name="notification-ticket"),
    # Mobile-first admin UI (Phase 4): one static page, client-side routes under /app/.
    path("", RedirectView.as_view(url="/app/", permanent=False)),
    path("app/", app_shell, name="app"),
    # Chương trình quà nhóm: API cho trang Nhóm Zalo + link duyệt chủ bấm từ Zalo.
    path("api/gifts/programme/", GiftProgrammeView.as_view(), name="gift-programme"),
    path("qua-tuan/<str:token>/", weekly_approval, name="gift-weekly-approval"),
    # AIVA -> Zalo AI (service token + HMAC; 503 while AIVA_INTEGRATION_MODE=off)
    path("api/integration/v1/", include("apps.integrations.aiva.urls")),
    path(
        "api/integrations/aiva/status/",
        IntegrationStatusView.as_view(),
        name="aiva-integration-status",
    ),
    # Phase 6: the tenant's live (real-data) enrollment, review and stop buttons
    path("api/integrations/aiva/live/", LiveStatusView.as_view(), name="aiva-live"),
    path(
        "api/integrations/aiva/live/<str:op>/",
        LiveActionView.as_view(),
        name="aiva-live-action",
    ),
    # "Khách để lại số": where new leads go, API keys, and the read API for customers' tools
    path("api/lead-delivery/", LeadDeliveryView.as_view(), name="lead-delivery"),
    path("api/lead-delivery/test/", LeadDeliveryTestView.as_view(), name="lead-delivery-test"),
    path("api/lead-api-keys/", LeadApiKeyListView.as_view(), name="lead-api-keys"),
    path("api/lead-api-keys/<int:pk>/", LeadApiKeyDetailView.as_view(), name="lead-api-key"),
    path("api/v1/leads/", ExternalLeadListView.as_view(), name="external-leads"),
    path("api/v1/leads/<int:pk>/", ExternalLeadDetailView.as_view(), name="external-lead"),
    path("api/", include("apps.accounts.urls")),
    path("api/", include(router.urls)),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
]
