"""Self-service for the signed-in user: own name, phone, e-mail and password.

Changing the e-mail or the password asks for the current password again: the e-mail is where a
"forgot password" link goes, so a borrowed unlocked phone must not be enough to take an account.
"""

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from drf_spectacular.openapi import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from common.audit import log_action

from .models import User
from .password_reset import revoke_refresh_tokens

WRONG_CURRENT_MESSAGE = "Mật khẩu hiện tại không đúng."


class ProfileSerializer(serializers.ModelSerializer):
    current_password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    phone = serializers.RegexField(
        r"^\+?[0-9 .-]{8,20}\Z",
        required=False,
        allow_blank=True,
        error_messages={"invalid": "Số điện thoại không hợp lệ."},
    )

    class Meta:
        model = User
        fields = ["first_name", "last_name", "phone", "email", "current_password"]

    def validate_email(self, value):
        value = value.strip().lower()
        if not value:
            raise serializers.ValidationError("Cần có email để lấy lại mật khẩu khi quên.")
        if User.objects.filter(email__iexact=value).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError("Email này đã được một tài khoản khác dùng.")
        return value

    def validate(self, attrs):
        password = attrs.pop("current_password", "")
        new_email = attrs.get("email")
        if new_email is not None and new_email != (self.instance.email or "").lower():
            if not self.instance.check_password(password):
                raise serializers.ValidationError({"current_password": [WRONG_CURRENT_MESSAGE]})
        return attrs


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(max_length=128)
    new_password = serializers.CharField(min_length=8, max_length=128)

    def validate_current_password(self, value):
        if not self.context["user"].check_password(value):
            raise serializers.ValidationError(WRONG_CURRENT_MESSAGE)
        return value

    def validate(self, attrs):
        if attrs["current_password"] == attrs["new_password"]:
            raise serializers.ValidationError(
                {"new_password": ["Mật khẩu mới phải khác mật khẩu hiện tại."]}
            )
        try:
            validate_password(attrs["new_password"], user=self.context["user"])
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"new_password": list(exc.messages)}) from exc
        return attrs


class ChangePasswordView(APIView):
    """Set a new password; every other device is logged out, this one gets a fresh session."""

    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_change_password"

    @extend_schema(request=ChangePasswordSerializer, responses={200: OpenApiTypes.OBJECT})
    def post(self, request):
        user = request.user
        serializer = ChangePasswordSerializer(data=request.data, context={"user": user})
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            user.set_password(serializer.validated_data["new_password"])
            user.save(update_fields=["password"])
            revoked = revoke_refresh_tokens(user)
            refresh = RefreshToken.for_user(user)
        log_action(
            "auth.password_changed",
            tenant=user.tenant,
            user=user,
            obj=user,
            changes={"sessions_revoked": revoked},
            request=request,
        )
        return Response(
            {
                "detail": "Đã đổi mật khẩu. Các thiết bị khác đã bị đăng xuất.",
                "access": str(refresh.access_token),
                "refresh": str(refresh),
            }
        )
