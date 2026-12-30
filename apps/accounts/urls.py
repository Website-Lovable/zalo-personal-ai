from django.urls import path
from rest_framework.routers import DefaultRouter

from apps.affiliate.views import (
    OperatorCommissionExportView,
    OperatorCommissionPayView,
    OperatorCommissionsView,
    OperatorCommissionVoidView,
)
from apps.billing.operator_views import (
    OperatorConfirmPaymentView,
    OperatorGrantView,
    OperatorManualPaymentView,
    OperatorPlanDetailView,
    OperatorPlansView,
    OperatorRefundView,
    OperatorRevenueExportView,
    OperatorRevenueView,
    OperatorSettingsView,
)
from apps.billing.views import OperatorPaymentsView

from . import password_reset, profile, signup, views

router = DefaultRouter()
router.register("users", views.UserViewSet, basename="user")
router.register("invites", views.StaffInviteViewSet, basename="invite")
router.register("channel-members", views.ChannelMemberViewSet, basename="channel-member")

auth_urlpatterns = [
    path("login/", views.LoginView.as_view(), name="auth-login"),
    path("plans/", signup.PlansView.as_view(), name="auth-plans"),
    path("register/", signup.RegisterView.as_view(), name="auth-register"),
    path("register/verify/", signup.VerifyEmailView.as_view(), name="auth-register-verify"),
    path("register/resend/", signup.ResendVerifyView.as_view(), name="auth-register-resend"),
    path("refresh-token/", views.RefreshTokenView.as_view(), name="auth-refresh"),
    path("logout/", views.LogoutView.as_view(), name="auth-logout"),
    path("me/", views.MeView.as_view(), name="auth-me"),
    path("change-password/", profile.ChangePasswordView.as_view(), name="auth-change-password"),
    path("invite/<uuid:token>/", views.AcceptInviteView.as_view(), name="auth-accept-invite"),
    path(
        "password-reset/",
        password_reset.PasswordResetRequestView.as_view(),
        name="auth-password-reset",
    ),
    path(
        "password-reset/confirm/",
        password_reset.PasswordResetConfirmView.as_view(),
        name="auth-password-reset-confirm",
    ),
]

urlpatterns = [
    path("tenant/", views.TenantView.as_view(), name="tenant"),
    path("audit-log/", views.AuditLogView.as_view(), name="audit-log"),
    path("plan/", views.PlanView.as_view(), name="plan"),
    path("plan/upgrade-request/", signup.UpgradeRequestView.as_view(), name="plan-upgrade-request"),
    path("operator/tenants/", views.OperatorTenantsView.as_view(), name="operator-tenants"),
    path(
        "operator/tenants/<int:pk>/",
        views.OperatorTenantDetailView.as_view(),
        name="operator-tenant-detail",
    ),
    path(
        "operator/tenants/<int:pk>/impersonate/",
        views.OperatorImpersonateView.as_view(),
        name="operator-tenant-impersonate",
    ),
    path(
        "operator/impersonate/exit/",
        views.OperatorImpersonateExitView.as_view(),
        name="operator-impersonate-exit",
    ),
    path("operator/payments/", OperatorPaymentsView.as_view(), name="operator-payments"),
    path(
        "operator/payments/<str:order_code>/confirm/",
        OperatorConfirmPaymentView.as_view(),
        name="operator-payment-confirm",
    ),
    path(
        "operator/tenants/<int:pk>/grant/",
        OperatorGrantView.as_view(),
        name="operator-tenant-grant",
    ),
    path(
        "operator/tenants/<int:pk>/payments/",
        OperatorManualPaymentView.as_view(),
        name="operator-tenant-payment",
    ),
    path("operator/settings/", OperatorSettingsView.as_view(), name="operator-settings"),
    path("operator/plans/", OperatorPlansView.as_view(), name="operator-plans"),
    path("operator/plans/<str:tier>/", OperatorPlanDetailView.as_view(), name="operator-plan"),
    path("operator/revenue/", OperatorRevenueView.as_view(), name="operator-revenue"),
    path(
        "operator/revenue/<int:pk>/refund/",
        OperatorRefundView.as_view(),
        name="operator-revenue-refund",
    ),
    path(
        "operator/revenue/export/",
        OperatorRevenueExportView.as_view(),
        name="operator-revenue-export",
    ),
    path("operator/commissions/", OperatorCommissionsView.as_view(), name="operator-commissions"),
    path(
        "operator/commissions/export/",
        OperatorCommissionExportView.as_view(),
        name="operator-commissions-export",
    ),
    path(
        "operator/commissions/<int:pk>/pay/",
        OperatorCommissionPayView.as_view(),
        name="operator-commission-pay",
    ),
    path(
        "operator/commissions/<int:pk>/void/",
        OperatorCommissionVoidView.as_view(),
        name="operator-commission-void",
    ),
    *router.urls,
]
