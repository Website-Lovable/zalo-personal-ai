from django.urls import path

from . import views

urlpatterns = [
    path("health/", views.HealthView.as_view(), name="ops-health"),
    path("platform/", views.PlatformHealthView.as_view(), name="ops-platform"),
    path("tenants/", views.TenantMonitorView.as_view(), name="ops-tenants"),
    path("alerts/", views.AlertListView.as_view(), name="ops-alerts"),
    path("alerts/settings/", views.AlertSettingsView.as_view(), name="ops-alert-settings"),
    path("alerts/test/", views.AlertTestView.as_view(), name="ops-alert-test"),
    path("quota/", views.QuotaView.as_view(), name="ops-quota"),
    path("onboarding/", views.OnboardingView.as_view(), name="ops-onboarding"),
    path("onboarding/template/", views.ApplyTemplateView.as_view(), name="ops-template"),
]
