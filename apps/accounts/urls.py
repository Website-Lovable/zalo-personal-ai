from django.urls import path
from rest_framework.routers import DefaultRouter

from . import password_reset, views

router = DefaultRouter()
router.register("users", views.UserViewSet, basename="user")
router.register("invites", views.StaffInviteViewSet, basename="invite")
router.register("channel-members", views.ChannelMemberViewSet, basename="channel-member")

auth_urlpatterns = [
    path("login/", views.LoginView.as_view(), name="auth-login"),
    path("register/", views.RegisterView.as_view(), name="auth-register"),
    path("refresh-token/", views.RefreshTokenView.as_view(), name="auth-refresh"),
    path("logout/", views.LogoutView.as_view(), name="auth-logout"),
    path("me/", views.MeView.as_view(), name="auth-me"),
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
    path("operator/tenants/", views.OperatorTenantsView.as_view(), name="operator-tenants"),
    path(
        "operator/tenants/<int:pk>/",
        views.OperatorTenantDeleteView.as_view(),
        name="operator-tenant-delete",
    ),
    *router.urls,
]
