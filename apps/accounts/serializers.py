import os
from datetime import timedelta

from django.contrib.auth import password_validation
from django.db import transaction
from django.utils import timezone
from rest_framework import exceptions, serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from common.audit import log_action
from common.limits import check_limit

from .models import ChannelMember, StaffInvite, Tenant, User


def ensure_username_free(value: str, exclude_pk=None) -> None:
    """Names that differ only in upper/lower case would be two accounts people mix up."""
    qs = User.objects.filter(username__iexact=value)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    if qs.exists():
        raise serializers.ValidationError("Tên đăng nhập đã tồn tại.")


def ensure_seat_free(tenant, *, count_invites: bool) -> None:
    """Raise when the plan has no room for one more user. Open invites hold a seat too, so an
    owner is told while sending the invite instead of the colleague when opening it."""
    used = User.objects.filter(tenant=tenant).count()
    if count_invites:
        used += StaffInvite.objects.filter(
            tenant=tenant, used_at__isnull=True, expires_at__gt=timezone.now()
        ).count()
    ok, msg = check_limit(tenant, "users", used)
    if not ok:
        raise serializers.ValidationError({"non_field_errors": [msg]})


class TenantSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tenant
        fields = [
            "id",
            "name",
            "slug",
            "subscription_tier",
            "is_active",
            "settings",
            "external_ref",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "slug",
            "is_active",
            "subscription_tier",
            "created_at",
            "updated_at",
        ]

    # Keys the owner must not write through PATCH /api/tenant/: plan limits, features opened by
    # the operator, signup state and paid-period bookkeeping decide what the tenant pays for
    # (apps/billing); demo_account marks a throw-away tenant (common/demo_accounts.py).
    PROTECTED_SETTINGS = ("limits", "features", "signup", "billing", "demo_account")

    def validate_settings(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("settings phải là một object.")
        current = (self.instance.settings or {}) if self.instance else {}
        cleaned = {k: v for k, v in value.items() if k not in self.PROTECTED_SETTINGS}
        for key in self.PROTECTED_SETTINGS:
            if key in current:
                cleaned[key] = current[key]
        return cleaned


class UserSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False, min_length=8)

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "phone",
            "staff_ref",
            "role",
            "is_active",
            "is_staff",
            "password",
            "tenant",
        ]
        read_only_fields = ["id", "tenant", "is_staff"]

    def validate_username(self, value):
        if not self.instance or value != self.instance.username:
            ensure_username_free(value, exclude_pk=getattr(self.instance, "pk", None))
        return value

    def validate_role(self, value):
        """The owner role is never handed out through the user form: a second owner could lock
        the first one out, and nobody could undo it."""
        if value == User.Role.OWNER and getattr(self.instance, "role", None) != User.Role.OWNER:
            raise serializers.ValidationError("Không thể đặt thêm Chủ tài khoản.")
        return value

    def validate(self, attrs):
        if self.instance is not None and self.instance.role == User.Role.OWNER:
            # Without this an owner could demote or lock itself and the company would be left
            # with nobody able to pay, manage users or undo the change.
            if attrs.get("role", User.Role.OWNER) != User.Role.OWNER:
                raise serializers.ValidationError(
                    {"role": ["Không thể đổi vai của Chủ tài khoản."]}
                )
            if attrs.get("is_active", True) is False:
                raise serializers.ValidationError(
                    {"is_active": ["Không thể khóa đăng nhập của Chủ tài khoản."]}
                )
        return attrs

    def validate_password(self, value):
        password_validation.validate_password(value)
        return value

    def create(self, validated_data):
        password = validated_data.pop("password", None)
        user = User(**validated_data)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save()
        return user

    def update(self, instance, validated_data):
        password = validated_data.pop("password", None)
        for key, value in validated_data.items():
            setattr(instance, key, value)
        if password:
            instance.set_password(password)
        instance.save()
        return instance


class ChannelMemberSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)
    channel_name = serializers.CharField(source="channel.name", read_only=True)

    class Meta:
        model = ChannelMember
        fields = ["id", "channel", "channel_name", "user", "username", "created_at"]
        read_only_fields = ["id", "created_at"]


class StaffInviteSerializer(serializers.ModelSerializer):
    invite_url = serializers.SerializerMethodField()
    is_valid = serializers.SerializerMethodField()

    class Meta:
        model = StaffInvite
        fields = [
            "id",
            "email",
            "role",
            "token",
            "expires_at",
            "used_at",
            "invite_url",
            "is_valid",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "token",
            "expires_at",
            "used_at",
            "invite_url",
            "is_valid",
            "created_at",
        ]

    def get_invite_url(self, obj) -> str:
        path = f"/app/#/invite/{obj.token}"
        base_url = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
        if base_url:
            return f"{base_url}{path}"
        request = self.context.get("request")
        if request:
            return request.build_absolute_uri(path)
        return path

    def get_is_valid(self, obj) -> bool:
        return obj.is_valid()

    def validate_role(self, value):
        """An invite must never hand out more power than its sender has: admins can create
        invites, so without this an admin could invite an owner and take the account over."""
        if value == User.Role.OWNER:
            raise serializers.ValidationError("Không thể mời thêm Chủ tài khoản.")
        if value == User.Role.ADMIN and not self.context["request"].user.has_role("owner"):
            raise serializers.ValidationError("Chỉ chủ tài khoản được mời vai Quản trị.")
        return value

    def create(self, validated_data):
        ensure_seat_free(self.context["tenant"], count_invites=True)
        validated_data["tenant"] = self.context["tenant"]
        validated_data["invited_by"] = self.context["request"].user
        validated_data["expires_at"] = timezone.now() + timedelta(days=7)
        return super().create(validated_data)


class AcceptInviteSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, min_length=8)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)

    def validate_username(self, value):
        ensure_username_free(value)
        return value

    def validate_password(self, value):
        password_validation.validate_password(value)
        return value

    @transaction.atomic
    def create(self, validated_data):
        # Lock the tenant, then the invite: two people opening the same link at once must not
        # both get in, and two invites must not both take the last seat.
        tenant = Tenant.objects.select_for_update().get(pk=self.context["invite"].tenant_id)
        invite = StaffInvite.objects.select_for_update().get(pk=self.context["invite"].pk)
        if not invite.is_valid():
            raise exceptions.NotFound("Liên kết mời không hợp lệ hoặc đã hết hạn.")
        ensure_seat_free(tenant, count_invites=False)
        user = User(
            username=validated_data["username"],
            first_name=validated_data.get("first_name", ""),
            email=invite.email,
            tenant=invite.tenant,
            role=invite.role,
        )
        user.set_password(validated_data["password"])
        user.save()
        invite.used_at = timezone.now()
        invite.save(update_fields=["used_at"])
        log_action(
            "user.invite_accepted",
            tenant=invite.tenant,
            user=user,
            obj=user,
            changes={"role": user.role, "invited_by": invite.invited_by_id},
            request=self.context.get("request"),
        )
        return user

    def to_representation(self, user):
        refresh = RefreshToken.for_user(user)
        return {
            "user": UserSerializer(user).data,
            "access": str(refresh.access_token),
            "refresh": str(refresh),
        }


def resolve_login(typed: str) -> str:
    """The username meant by what the person typed: the exact name, the same name in another
    case (phones capitalise the first letter), or the account's e-mail. An ambiguous match is
    left as typed, so the login simply fails."""
    typed = str(typed or "").strip()
    if not typed or User.objects.filter(username=typed).exists():
        return typed
    for lookup in ("username__iexact", "email__iexact"):
        names = list(User.objects.filter(**{lookup: typed}).values_list("username", flat=True)[:2])
        if len(names) == 1:
            return names[0]
    return typed


class TenantTokenObtainPairSerializer(TokenObtainPairSerializer):
    """JWT login; adds tenant + role claims (informational, server re-checks on each call)."""

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["tenant_id"] = user.tenant_id
        token["role"] = user.role
        return token

    def validate(self, attrs):
        attrs[self.username_field] = resolve_login(attrs[self.username_field])
        data = super().validate(attrs)
        tenant = self.user.tenant
        if tenant is not None and not tenant.is_active and not self.user.is_staff:
            # Disabled by the operator: refuse before a token is handed out.
            raise exceptions.PermissionDenied(
                "Tài khoản của đơn vị này đang bị vô hiệu hóa. Vui lòng liên hệ quản trị viên."
            )
        log_action(
            "auth.login",
            user=self.user,
            tenant=self.user.tenant,
            request=self.context.get("request"),
        )
        data["role"] = self.user.role
        data["tenant_id"] = self.user.tenant_id
        return data
