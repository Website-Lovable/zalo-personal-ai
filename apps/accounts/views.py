from urllib.parse import urlencode

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import models, transaction
from django.db.models import ProtectedError
from drf_spectacular.openapi import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import permissions, viewsets
from rest_framework.exceptions import AuthenticationFailed, NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from common.api_input import int_param
from common.audit import log_action
from common.limits import check_limit, get_limits
from common.models import AuditLog
from common.tenancy import get_request_tenant

from . import impersonation
from .models import ChannelMember, StaffInvite, Tenant, User
from .profile import ProfileSerializer
from .rbac import ROLE_LEVELS, IsTenantMember, RolePermission
from .serializers import (
    AcceptInviteSerializer,
    ChannelMemberSerializer,
    StaffInviteSerializer,
    TenantSerializer,
    TenantTokenObtainPairSerializer,
    UserSerializer,
    ensure_username_free,
    resolve_login,
)
from .signup import is_pending_verification


class LoginView(TokenObtainPairView):
    serializer_class = TenantTokenObtainPairSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_login"

    def post(self, request, *args, **kwargs):
        try:
            return super().post(request, *args, **kwargs)
        except (AuthenticationFailed, InvalidToken):
            username = resolve_login(str(request.data.get("username", ""))[:150])
            user = User.objects.filter(username=username).select_related("tenant").first()
            log_action(
                "auth.login_failed",
                tenant=user.tenant if user else None,
                user=None,
                changes={"username": username},
                request=request,
            )
            # Right password but e-mail not confirmed yet: say so instead of "wrong password".
            password = str(request.data.get("password", ""))
            if user and is_pending_verification(user) and user.check_password(password):
                return Response(
                    {
                        "code": "email_not_verified",
                        "email": user.email,
                        "detail": (
                            "Tài khoản chưa được kích hoạt. Vui lòng bấm vào liên kết kích hoạt "
                            f"đã gửi tới {user.email}."
                        ),
                    },
                    status=403,
                )
            raise


class RefreshTokenView(TokenRefreshView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_refresh"


class LogoutView(APIView):
    """Revoke the refresh token so it cannot mint new access tokens after logout.

    The short-lived access token (JWT_ACCESS_MINUTES) simply expires. Idempotent: an
    unknown, expired or already revoked token still answers 204 so logout never fails.
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_refresh"

    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        raw = request.data.get("refresh") if hasattr(request.data, "get") else None
        if raw:
            try:
                token = RefreshToken(str(raw))
                token.blacklist()
            except TokenError:
                return Response(status=204)
            user = User.objects.filter(id=token.get("user_id")).only("id", "tenant_id").first()
            log_action(
                "auth.logout", tenant=user.tenant if user else None, user=user, request=request
            )
        return Response(status=204)


class MeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(responses=UserSerializer)
    def get(self, request):
        data = UserSerializer(request.user).data
        # "Xem với tư cách khách": the UI shows the banner from this block.
        info = impersonation.claims(request)
        if info:
            tenant = getattr(request.user, "tenant", None)
            data["impersonation"] = {
                "active": True,
                "by_username": info["by_username"],
                "tenant_name": tenant.name if tenant else "",
                "read_only": True,
            }
        return Response(data)

    @extend_schema(request=ProfileSerializer, responses=UserSerializer)
    def patch(self, request):
        """Own name, phone and e-mail (the e-mail needs the current password)."""
        serializer = ProfileSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        log_action(
            "user.profile_updated",
            obj=user,
            tenant=user.tenant,
            changes={"fields": sorted(serializer.validated_data)},
            request=request,
        )
        return Response(UserSerializer(user).data)


class TenantView(APIView):
    """GET for every member; PATCH (name, settings, external_ref) owner only."""

    permission_classes = [IsTenantMember, RolePermission]
    write_role = "owner"

    @extend_schema(responses=TenantSerializer)
    def get(self, request):
        return Response(TenantSerializer(get_request_tenant(request)).data)

    @extend_schema(request=TenantSerializer, responses=TenantSerializer)
    def patch(self, request):
        tenant = get_request_tenant(request)
        serializer = TenantSerializer(tenant, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        log_action(
            "tenant.updated",
            tenant=tenant,
            obj=tenant,
            changes=dict(serializer.validated_data),
            request=request,
        )
        return Response(serializer.data)


class UserViewSet(viewsets.ModelViewSet):
    """Tenant user management (owner only for writes; admins can list)."""

    serializer_class = UserSerializer
    permission_classes = [IsTenantMember, RolePermission]
    read_role = "admin"
    write_role = "owner"
    queryset = User.objects.all().order_by("id")
    # The staff page searches a long list by person, not by internal id.
    search_fields = ["username", "email", "first_name", "last_name", "staff_ref"]
    filterset_fields = ["role", "is_active"]

    def get_queryset(self):
        qs = super().get_queryset().filter(tenant=get_request_tenant(self.request))
        # Read top-down: the owner first, then admins, then the rest — the order a person
        # expects on "Nhân viên", instead of the order the rows happened to be created in.
        return qs.annotate(
            role_rank=models.Case(
                *[
                    models.When(role=role, then=models.Value(rank))
                    for role, rank in ROLE_LEVELS.items()
                ],
                default=models.Value(0),
                output_field=models.IntegerField(),
            )
        ).order_by("-role_rank", "username", "id")

    def perform_create(self, serializer):
        tenant = get_request_tenant(self.request)
        current = User.objects.filter(tenant=tenant).count()
        ok, msg = check_limit(tenant, "users", current)
        if not ok:
            raise ValidationError({"non_field_errors": [msg]})
        user = serializer.save(tenant=tenant)
        log_action(
            "user.created",
            obj=user,
            tenant=user.tenant,
            changes={"role": user.role, "username": user.username},
            request=self.request,
        )

    def perform_update(self, serializer):
        user = serializer.save()
        log_action(
            "user.updated",
            obj=user,
            tenant=user.tenant,
            changes=dict(serializer.validated_data),
            request=self.request,
        )

    def perform_destroy(self, instance):
        """Hard delete of a staff account. The owner account and yourself are protected.

        Related records keep their history: conversations, messages and audit entries point
        to the user with SET_NULL, and the audit entry below keeps the username.
        """
        if instance.pk == self.request.user.pk:
            raise ValidationError({"detail": "Không thể tự xóa tài khoản của chính mình."})
        if instance.role == User.Role.OWNER:
            raise ValidationError({"detail": "Không thể xóa tài khoản Chủ tài khoản."})
        snapshot = {"username": instance.username, "email": instance.email, "role": instance.role}
        try:
            with transaction.atomic():
                log_action(
                    "user.deleted",
                    obj=instance,
                    tenant=instance.tenant,
                    changes=snapshot,
                    request=self.request,
                )
                instance.delete()
        except ProtectedError as exc:
            msg = "Người dùng này còn gắn với hồ sơ cần lưu (xác nhận rủi ro), không xóa được."
            raise ValidationError({"detail": msg}) from exc


class StaffInviteViewSet(viewsets.ModelViewSet):
    """Create and list staff invite links (admin+)."""

    serializer_class = StaffInviteSerializer
    permission_classes = [IsTenantMember, RolePermission]
    read_role = "admin"
    write_role = "admin"
    http_method_names = ["get", "post", "delete", "head", "options"]
    queryset = StaffInvite.objects.all().order_by("-created_at")
    search_fields = ["email"]

    def get_queryset(self):
        return super().get_queryset().filter(tenant=get_request_tenant(self.request))

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        ctx["tenant"] = get_request_tenant(self.request)
        return ctx

    def perform_destroy(self, instance):
        log_action("invite.deleted", obj=instance, tenant=instance.tenant, request=self.request)
        instance.delete()


class AcceptInviteView(APIView):
    """Public endpoint: validate a token and create the invited user account."""

    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_invite"

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request, token):
        invite = StaffInvite.objects.select_related("tenant").filter(token=token).first()
        if not invite or not invite.is_valid():
            raise NotFound("Liên kết mời không hợp lệ hoặc đã hết hạn.")
        return Response(
            {
                "email": invite.email,
                "role": invite.role,
                "tenant_name": invite.tenant.name,
            }
        )

    @extend_schema(request=AcceptInviteSerializer, responses={201: OpenApiTypes.OBJECT})
    def post(self, request, token):
        invite = StaffInvite.objects.select_related("tenant").filter(token=token).first()
        if not invite or not invite.is_valid():
            raise NotFound("Liên kết mời không hợp lệ hoặc đã hết hạn.")
        serializer = AcceptInviteSerializer(
            data=request.data, context={"invite": invite, "request": request}
        )
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(serializer.to_representation(user), status=201)


class ChannelMemberViewSet(viewsets.ModelViewSet):
    """Manage which channels a staff member can access (admin+)."""

    serializer_class = ChannelMemberSerializer
    permission_classes = [IsTenantMember, RolePermission]
    read_role = "admin"
    write_role = "admin"
    http_method_names = ["get", "post", "delete", "head", "options"]
    queryset = ChannelMember.objects.select_related("user", "channel").all()
    filterset_fields = ["channel", "user"]

    def get_queryset(self):
        return super().get_queryset().filter(user__tenant=get_request_tenant(self.request))

    def perform_create(self, serializer):
        tenant = get_request_tenant(self.request)
        user = serializer.validated_data["user"]
        if user.tenant_id != tenant.id:
            raise ValidationError({"user": "Người dùng không thuộc tenant này."})
        if serializer.validated_data["channel"].tenant_id != tenant.id:
            raise ValidationError({"channel": "Kênh không thuộc tenant này."})
        serializer.save()
        log_action(
            "channel_member.added",
            tenant=tenant,
            obj=user,
            request=self.request,
            changes={"channel_id": serializer.instance.channel_id},
        )

    def perform_destroy(self, instance):
        log_action(
            "channel_member.removed",
            tenant=get_request_tenant(self.request),
            obj=instance.user,
            request=self.request,
            changes={"channel_id": instance.channel_id},
        )
        instance.delete()


# "Nhật ký hệ thống" is read by a person, not by a machine: the entries are grouped the way
# the admin UI lists them ("Người dùng", "Kênh Zalo", …) so one tap narrows ~100 action codes
# down to the handful that answer "who changed what". Keys match AUDIT_GROUP in staff.js.
AUDIT_GROUPS = {
    "nguoi_dung": ["user.", "invite.", "auth.", "channel_member."],
    "kenh": ["channel.", "zalo_group."],
    "tro_ly": ["ai.", "ai_", "permission_rule.", "memory.", "design.", "music.", "knowledge_"],
    "tin_nhan": ["message.", "reply.", "approval.", "conversation.", "owner_send."],
    "khach_hang": ["contact.", "contact_group.", "crs.", "lead.", "lead_"],
    "goi_thanh_toan": ["billing.", "tenant.", "operator.", "affiliate."],
    "he_thong": ["ops.", "aiva.", "dashboard.", "kpi.", "gift_program.", "cluster."],
}


class AuditLogView(APIView):
    """Paginated audit log for the current tenant (admin+)."""

    permission_classes = [IsTenantMember, RolePermission]
    read_role = "admin"

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        tenant = get_request_tenant(request)
        qs = AuditLog.objects.for_tenant(tenant).order_by("-timestamp")
        action_filter = request.query_params.get("action")
        if action_filter:
            qs = qs.filter(action__startswith=action_filter)
        group = request.query_params.get("group")
        if group in AUDIT_GROUPS:
            prefixes = models.Q()
            for prefix in AUDIT_GROUPS[group]:
                prefixes |= models.Q(action__startswith=prefix)
            qs = qs.filter(prefixes)
        search = (request.query_params.get("q") or "").strip()
        # The Vietnamese names of the actions live in the UI (AUDIT_ACTION in staff.js), so for
        # a search like "xóa kênh" it sends along the codes whose name matches.
        codes = [c for c in request.query_params.get("codes", "").split(",") if c][:200]
        if search:
            qs = qs.filter(
                models.Q(action__in=codes)
                | models.Q(action__icontains=search)
                | models.Q(model_name__icontains=search)
                | models.Q(object_id=search)
                | models.Q(user__username__icontains=search)
                | models.Q(user__email__icontains=search)
                | models.Q(user__first_name__icontains=search)
                | models.Q(user__last_name__icontains=search)
            )
        limit = int_param(request, "page_size", 50, low=1, high=200)
        offset = int_param(request, "offset", 0)
        total = qs.count()
        entries = qs[offset : offset + limit]
        results = [
            {
                "id": e.id,
                "action": e.action,
                "model_name": e.model_name,
                "object_id": e.object_id,
                "changes": e.changes,
                "user_id": e.user_id,
                "username": e.user.username if e.user_id else None,
                "name": (e.user.get_full_name() or e.user.username) if e.user_id else None,
                "timestamp": e.timestamp.isoformat(),
            }
            for e in entries.select_related("user")
        ]
        next_offset = offset + limit if offset + limit < total else None
        # ``next`` is a URL so the shared "Tải thêm" button (moreButton) can follow it; the
        # plain offset stays as ``next_offset`` for callers that counted on the old number.
        next_url = None
        if next_offset is not None:
            params = {"page_size": limit, "offset": next_offset}
            if action_filter:
                params["action"] = action_filter
            if group in AUDIT_GROUPS:
                params["group"] = group
            if search:
                params["q"] = search
                if codes:
                    params["codes"] = ",".join(codes)
            next_url = "/api/audit-log/?" + urlencode(params)
        return Response(
            {"count": total, "results": results, "next": next_url, "next_offset": next_offset}
        )


class PlanView(APIView):
    """Current tenant plan, limits, and usage (every member can read)."""

    permission_classes = [IsTenantMember]

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        from apps.billing import usage as ai_usage
        from apps.channels.models import Channel
        from apps.contacts.models import Contact

        tenant = get_request_tenant(request)
        limits = get_limits(tenant)
        signup = (tenant.settings or {}).get("signup") or {}
        return Response(
            {
                "tier": tenant.subscription_tier,
                "requested_tier": signup.get("requested_tier"),
                "limits": limits,
                "usage": {
                    "channels": Channel.objects.for_tenant(tenant).alive().count(),
                    "users": User.objects.filter(tenant=tenant).count(),
                    "contacts": Contact.objects.for_tenant(tenant).count(),
                    "ai_turns_month": ai_usage.turns_used(tenant),
                },
            }
        )


@extend_schema_view(
    get=extend_schema(responses={200: OpenApiTypes.OBJECT}),
    post=extend_schema(responses={201: OpenApiTypes.OBJECT}),
)
class OperatorTenantsView(APIView):
    """Operator console: list all tenants (Django staff/superuser only)."""

    permission_classes = [permissions.IsAdminUser]
    serializer_class = None  # suppresses drf_spectacular.W002

    def get(self, request):
        from apps.billing import usage as ai_usage
        from apps.billing.models import PlanGrant
        from apps.billing.trial import state as trial_state
        from apps.channels.models import Channel

        qs = Tenant.objects.all().order_by("-created_at")
        limit = int_param(request, "page_size", 50, low=1, high=200)
        offset = int_param(request, "offset", 0)
        total = qs.count()
        # Tenants the console may not disable / delete: the operator's own and any holding a
        # platform admin account (same rule as _guard_operator_target).
        protected = set(
            User.objects.filter(models.Q(is_staff=True) | models.Q(is_superuser=True))
            .exclude(tenant=None)
            .values_list("tenant_id", flat=True)
        )
        protected.add(getattr(request.user, "tenant_id", None))
        owners = {
            u.tenant_id: u
            for u in User.objects.filter(tenant__in=qs[offset : offset + limit], role="owner").only(
                "tenant_id", "first_name", "last_name", "email", "phone"
            )
        }
        gifts = {
            g.tenant_id: {
                "tier": g.tier,
                "ends_at": g.ends_at.isoformat() if g.ends_at else None,
                "reason": g.reason,
            }
            for g in PlanGrant.objects.filter(
                tenant__in=qs[offset : offset + limit], ended_at__isnull=True
            )
        }
        rows = []
        for t in qs[offset : offset + limit].prefetch_related():
            owner = owners.get(t.id)
            rows.append(
                {
                    "id": t.id,
                    "name": t.name,
                    "slug": t.slug,
                    "tier": t.subscription_tier,
                    "is_active": t.is_active,
                    "requested_tier": ((t.settings or {}).get("signup") or {}).get(
                        "requested_tier"
                    ),
                    "self_signup": ((t.settings or {}).get("signup") or {}).get("source")
                    == "self_signup",
                    "users": User.objects.filter(tenant=t).count(),
                    "channels": Channel.objects.filter(tenant=t).alive().count(),
                    "created_at": t.created_at.isoformat(),
                    "protected": t.id in protected,
                    "trial": trial_state(t),
                    "gift": gifts.get(t.id),
                    "ai_turns": ai_usage.state(t),
                    "owner_name": owner.get_full_name() if owner else "",
                    "owner_email": owner.email if owner else "",
                    "owner_phone": owner.phone if owner else "",
                }
            )
        return Response({"count": total, "results": rows})

    def post(self, request):
        """Create a new tenant + owner account. Body: {tenant_name, username, email?, password}."""
        from django.utils.text import slugify

        tenant_name = str(request.data.get("tenant_name", "")).strip()
        username = str(request.data.get("username", "")).strip()
        email = str(request.data.get("email", "")).strip()
        password = str(request.data.get("password", ""))
        tier = str(request.data.get("tier", "basic"))

        errors = {}
        if not tenant_name:
            errors["tenant_name"] = ["Bắt buộc."]
        if not username:
            errors["username"] = ["Bắt buộc."]
        else:
            try:
                User._meta.get_field("username").run_validators(username)
                ensure_username_free(username)
            except DjangoValidationError as exc:
                errors["username"] = list(exc.messages)
            except ValidationError as exc:
                errors["username"] = exc.detail
        if len(tenant_name) > 255:
            errors["tenant_name"] = ["Tối đa 255 ký tự."]
        if email:
            try:
                validate_email(email)
            except DjangoValidationError:
                errors["email"] = ["Email không hợp lệ."]
        try:
            # The operator types a first password for a customer: same rules as signup.
            validate_password(password)
        except DjangoValidationError as exc:
            errors["password"] = list(exc.messages)
        if tier not in ("basic", "pro", "enterprise"):
            tier = "basic"
        if errors:
            raise ValidationError(errors)

        with transaction.atomic():
            base = slugify(tenant_name)[:40] or "tenant"
            slug, n = base, 1
            while Tenant.objects.filter(slug=slug).exists():
                n += 1
                slug = f"{base}-{n}"

            tenant = Tenant.objects.create(name=tenant_name, slug=slug, subscription_tier=tier)
            user = User(username=username, email=email, tenant=tenant, role=User.Role.OWNER)
            user.set_password(password)
            user.save()
            log_action(
                "operator.tenant_created",
                tenant=tenant,
                user=request.user,
                obj=tenant,
                changes={"tenant_name": tenant_name, "owner": username, "tier": tier},
                request=request,
            )
        return Response(
            {
                "id": tenant.id,
                "name": tenant.name,
                "slug": tenant.slug,
                "tier": tenant.subscription_tier,
                "owner_username": user.username,
            },
            status=201,
        )


def _guard_operator_target(request, tenant: Tenant) -> None:
    """Refuse disabling / deleting the operator's own tenant or one holding a platform admin."""
    if tenant.pk == getattr(request.user, "tenant_id", None):
        raise ValidationError({"detail": "Không thể thao tác với tenant mà bạn đang đăng nhập."})
    if (
        User.objects.filter(tenant=tenant)
        .filter(models.Q(is_staff=True) | models.Q(is_superuser=True))
        .exists()
    ):
        raise ValidationError(
            {"detail": "Tenant có tài khoản quản trị hệ thống, không thao tác qua màn này."}
        )


class OperatorTenantDetailView(APIView):
    """Operator console for one tenant (Django staff only).

    PATCH ``{"tier": ...}`` changes the plan (e.g. after a Pro / Enterprise payment).
    PATCH ``{"is_active": false|true}`` disables / re-enables the tenant: while disabled its
    users cannot log in or call the API and the AI never replies (``checker.skip_reason`` and
    ``dispatch_reply`` both check ``tenant.is_active``). Data and Zalo sessions are kept so
    re-enabling resumes where it stopped.
    DELETE ``{"confirm_name": "<exact tenant name>"}`` removes the tenant and ALL its data.
    """

    permission_classes = [permissions.IsAdminUser]
    serializer_class = None

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: OpenApiTypes.OBJECT})
    def patch(self, request, pk: int):
        if "is_active" in request.data:
            return self._set_active(request, pk)
        from apps.billing import grants
        from apps.billing.models import PlanGrant

        tier = str(request.data.get("tier", ""))
        if tier not in Tenant.Tier.values:
            raise ValidationError({"tier": ["Gói không hợp lệ."]})
        with transaction.atomic():
            tenant = Tenant.objects.select_for_update().filter(pk=pk).first()
            if tenant is None:
                raise NotFound()
            old = tenant.subscription_tier
            tenant.subscription_tier = tier
            billing = dict((tenant.settings or {}).get("billing") or {})
            if old != tier and billing.pop("locked", None):
                tenant.settings = {**(tenant.settings or {}), "billing": billing}
            if billing.get("auto_expire") or billing.get("gift"):
                # Set by hand = no longer the trial / online / gifted period that ends by
                # itself, even when the tier stays the same (paid by bank during a trial).
                billing.update(auto_expire=False, trial=False, gift=False)
                grants.close_open(tenant, PlanGrant.EndReason.REPLACED)
                tenant.settings = {**(tenant.settings or {}), "billing": billing}
            signup = dict((tenant.settings or {}).get("signup") or {})
            if signup.get("requested_tier"):
                signup["requested_tier"] = None
                tenant.settings = {**(tenant.settings or {}), "signup": signup}
            tenant.save(update_fields=["subscription_tier", "settings", "updated_at"])
            log_action(
                "operator.tenant_tier_changed",
                tenant=tenant,
                user=request.user,
                obj=tenant,
                changes={"from": old, "to": tier},
                request=request,
            )
        return Response({"id": tenant.id, "tier": tenant.subscription_tier, "requested_tier": None})

    def _set_active(self, request, pk: int):
        value = request.data.get("is_active")
        if not isinstance(value, bool):
            raise ValidationError({"is_active": ["Phải là true hoặc false."]})
        with transaction.atomic():
            tenant = Tenant.objects.select_for_update().filter(pk=pk).first()
            if tenant is None:
                raise NotFound("Không tìm thấy tenant.")
            _guard_operator_target(request, tenant)
            if tenant.is_active != value:
                tenant.is_active = value
                tenant.save(update_fields=["is_active", "updated_at"])
                log_action(
                    "operator.tenant_enabled" if value else "operator.tenant_disabled",
                    tenant=tenant,
                    user=request.user,
                    obj=tenant,
                    changes={"is_active": value},
                    request=request,
                )
        return Response({"id": tenant.id, "is_active": tenant.is_active})

    @extend_schema(request=OpenApiTypes.OBJECT, responses={204: None})
    def delete(self, request, pk: int):
        from apps.channels.models import Channel, ChannelRiskAcknowledgement
        from apps.channels.services import delete_channel
        from apps.contacts.models import Contact
        from apps.conversations.models import Conversation

        tenant = Tenant.objects.filter(pk=pk).first()
        if tenant is None:
            raise NotFound("Không tìm thấy tenant.")
        _guard_operator_target(request, tenant)
        confirm = str(request.data.get("confirm_name", "")).strip()
        if confirm != tenant.name.strip():
            raise ValidationError({"confirm_name": ["Tên tenant gõ lại không khớp."]})

        snapshot = {
            "tenant_id": tenant.pk,
            "name": tenant.name,
            "slug": tenant.slug,
            "users": list(User.objects.filter(tenant=tenant).values_list("username", flat=True)),
            "channels": Channel.objects.filter(tenant=tenant).count(),
            "contacts": Contact.objects.filter(tenant=tenant).count(),
            "conversations": Conversation.objects.filter(tenant=tenant).count(),
        }
        # Stop every Zalo session (personal sidecar logout, Bot deleteWebhook) before the data
        # disappears, so nothing keeps answering on behalf of a deleted tenant.
        for channel in Channel.objects.filter(tenant=tenant).alive():
            delete_channel(channel, request.user)
        with transaction.atomic():
            # acknowledged_by is PROTECT; these records belong to the tenant being deleted.
            ChannelRiskAcknowledgement.objects.filter(tenant=tenant).delete()
            tenant.delete()
            # Written to the operator's own tenant so it survives the cascade.
            log_action(
                "operator.tenant_deleted", user=request.user, changes=snapshot, request=request
            )
        return Response(status=204)


@extend_schema_view(post=extend_schema(request=None, responses={200: OpenApiTypes.OBJECT}))
class OperatorImpersonateView(APIView):
    """ "Xem với tư cách khách": a read-only session in one customer's UI (staff only).

    Returns a short-lived access token for that tenant's owner account. The token carries the
    ``imp_by`` claim, and ``ImpersonationMiddleware`` refuses every write made with it, so the
    operator can look at the customer's screens but cannot send a Zalo message, change a
    setting, delete anything or pay. No refresh token is issued and the customer's password is
    never read or changed.
    """

    permission_classes = [permissions.IsAdminUser]
    serializer_class = None

    def post(self, request, pk: int):
        tenant = Tenant.objects.filter(pk=pk).first()
        if tenant is None:
            raise NotFound("Không tìm thấy tenant.")
        # Same guard as disable/delete: never your own tenant, never one holding a platform
        # admin account (that would be a way to borrow staff rights).
        _guard_operator_target(request, tenant)
        if not tenant.is_active:
            raise ValidationError(
                {"detail": "Tenant đang bị vô hiệu hóa, hãy kích hoạt lại trước khi xem."}
            )
        target = (
            User.objects.filter(tenant=tenant, role=User.Role.OWNER, is_active=True)
            .exclude(models.Q(is_staff=True) | models.Q(is_superuser=True))
            .order_by("id")
            .first()
        )
        if target is None:
            raise ValidationError({"detail": "Tenant chưa có tài khoản chủ đang hoạt động."})
        token = impersonation.issue_token(target, request.user)
        minutes = impersonation.session_minutes()
        # Written to the OPERATOR's own tenant, not the customer's: anh Sơn asked that the
        # customer not see a "someone looked at your account" line in their own Nhật ký. Who
        # looked, which tenant, when and from which IP are all kept here.
        log_action(
            "operator.impersonation_started",
            tenant=request.user.tenant,
            user=request.user,
            obj=tenant,
            changes={
                "tenant_id": tenant.pk,
                "tenant_name": tenant.name,
                "tenant_slug": tenant.slug,
                "as_user": target.username,
                "minutes": minutes,
            },
            request=request,
        )
        return Response(
            {
                "access": str(token),
                "expires_in": minutes * 60,
                "tenant_id": tenant.pk,
                "tenant_name": tenant.name,
                "username": target.username,
                "read_only": True,
            }
        )


@extend_schema_view(post=extend_schema(request=None, responses={204: None}))
class OperatorImpersonateExitView(APIView):
    """Leave "xem với tư cách khách" (called with the impersonation token, writes the audit
    entry). The browser then goes back to the staff account's own token."""

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = None

    def post(self, request):
        info = impersonation.claims(request)
        if info is None:
            raise ValidationError({"detail": "Bạn không ở chế độ xem với tư cách khách."})
        actor = User.objects.filter(pk=info["by"]).first()
        tenant = getattr(request.user, "tenant", None)
        # Same as above: the entry belongs to the operator's own tenant, never the customer's.
        log_action(
            "operator.impersonation_ended",
            tenant=getattr(actor, "tenant", None),
            user=actor,
            obj=tenant,
            changes={
                "tenant_id": tenant.pk if tenant else None,
                "tenant_name": tenant.name if tenant else "",
                "as_user": request.user.username,
            },
            request=request,
        )
        return Response(status=204)
