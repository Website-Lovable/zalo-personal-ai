import os
from datetime import timedelta

from django.contrib.auth import password_validation
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from common.audit import log_action

from .models import ChannelMember, StaffInvite, Tenant, User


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


class RegisterSerializer(serializers.Serializer):
    """Self-service signup: creates a tenant and its owner user."""

    tenant_name = serializers.CharField(max_length=255)
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField(required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, min_length=8)

    def validate_username(self, value):
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError("Tên đăng nhập đã tồn tại.")
        return value

    def validate_password(self, value):
        password_validation.validate_password(value)
        return value

    @staticmethod
    def _unique_slug(name: str) -> str:
        base = slugify(name) or "tenant"
        slug, n = base, 1
        while Tenant.objects.filter(slug=slug).exists():
            n += 1
            slug = f"{base}-{n}"
        return slug

    @transaction.atomic
    def create(self, validated_data):
        tenant = Tenant.objects.create(
            name=validated_data["tenant_name"],
            slug=self._unique_slug(validated_data["tenant_name"]),
        )
        user = User(
            username=validated_data["username"],
            email=validated_data.get("email", ""),
            tenant=tenant,
            role=User.Role.OWNER,
        )
        user.set_password(validated_data["password"])
        user.save()
        log_action(
            "tenant.registered",
            tenant=tenant,
            user=user,
            obj=tenant,
            request=self.context.get("request"),
        )
        return user

    def to_representation(self, user):
        refresh = RefreshToken.for_user(user)
        return {
            "user": UserSerializer(user).data,
            "tenant": TenantSerializer(user.tenant).data,
            "access": str(refresh.access_token),
            "refresh": str(refresh),
        }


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

    def create(self, validated_data):
        validated_data["tenant"] = self.context["tenant"]
        validated_data["invited_by"] = self.context["request"].user
        validated_data["expires_at"] = timezone.now() + timedelta(days=7)
        return super().create(validated_data)


class AcceptInviteSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, min_length=8)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)

    def validate_username(self, value):
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError("Tên đăng nhập đã tồn tại.")
        return value

    def validate_password(self, value):
        password_validation.validate_password(value)
        return value

    @transaction.atomic
    def create(self, validated_data):
        invite = self.context["invite"]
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


class TenantTokenObtainPairSerializer(TokenObtainPairSerializer):
    """JWT login; adds tenant + role claims (informational, server re-checks on each call)."""

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["tenant_id"] = user.tenant_id
        token["role"] = user.role
        return token

    def validate(self, attrs):
        data = super().validate(attrs)
        log_action(
            "auth.login",
            user=self.user,
            tenant=self.user.tenant,
            request=self.context.get("request"),
        )
        data["role"] = self.user.role
        data["tenant_id"] = self.user.tenant_id
        return data
