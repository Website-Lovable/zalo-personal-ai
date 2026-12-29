"""Forgot-password flow: request a reset link by e-mail, then set a new password.

- The link carries Django's signed one-time token (default_token_generator). It expires after
  PASSWORD_RESET_TIMEOUT seconds (30 minutes) and stops working as soon as the password changes,
  so it can be used only once.
- The request endpoint always answers the same way: it never reveals whether an e-mail exists.
- Requests are rate limited per client IP and per e-mail address (cache-backed DRF throttles).
- E-mail goes through the app's existing SMTP settings (the same channel as the alert e-mails).
"""

import hashlib
import logging

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.db import transaction
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle, SimpleRateThrottle
from rest_framework.views import APIView

from common.audit import log_action

from .models import User

logger = logging.getLogger(__name__)

GENERIC_REQUEST_MESSAGE = (
    "Nếu email này thuộc một tài khoản đang hoạt động, chúng tôi đã gửi liên kết đặt lại "
    "mật khẩu. Vui lòng kiểm tra hộp thư (kể cả thư rác). Liên kết có hiệu lực trong 30 phút."
)
INVALID_LINK_MESSAGE = "Liên kết đặt lại mật khẩu không hợp lệ hoặc đã hết hạn."


def _normalize_email(value) -> str:
    return str(value or "").strip().lower()[:254]


class PasswordResetEmailThrottle(SimpleRateThrottle):
    """Limit reset requests per target e-mail, whichever IP they come from."""

    scope = "auth_password_reset_email"

    def get_cache_key(self, request, view):
        email = _normalize_email(getattr(request, "data", {}).get("email"))
        if not email:
            return None  # the serializer rejects it with 400
        digest = hashlib.sha256(email.encode()).hexdigest()  # no plain e-mail in the cache
        return self.cache_format % {"scope": self.scope, "ident": digest}


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField(max_length=64)
    token = serializers.CharField(max_length=128)
    new_password = serializers.CharField(max_length=128, write_only=True)


def _user_from_uid(uid: str):
    try:
        pk = force_str(urlsafe_base64_decode(uid))
        return User.objects.select_related("tenant").get(pk=pk, is_active=True)
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        return None


def _eligible_users(email: str):
    """Active accounts with that e-mail and a password; accounts of a suspended tenant excluded."""
    users = User.objects.select_related("tenant").filter(email__iexact=email, is_active=True)
    return [
        u for u in users if u.has_usable_password() and (u.tenant_id is None or u.tenant.is_active)
    ]


def build_reset_url(request, user) -> str:
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    path = f"/app/#/reset-password/{uid}/{token}"
    base_url = (settings.PUBLIC_BASE_URL or "").rstrip("/")
    if base_url:
        return f"{base_url}{path}"
    return request.build_absolute_uri(path)


def _send_reset_email(request, user):
    minutes = settings.PASSWORD_RESET_TIMEOUT // 60
    name = user.get_full_name() or user.username
    message = (
        f"Xin chào {name},\n\n"
        f"Chúng tôi nhận được yêu cầu đặt lại mật khẩu cho tài khoản {settings.PRODUCT_NAME} "
        f"của bạn "
        f"(tên đăng nhập: {user.username}).\n\n"
        f"Bấm vào liên kết sau để đặt mật khẩu mới (hiệu lực {minutes} phút, chỉ dùng được "
        f"một lần):\n{build_reset_url(request, user)}\n\n"
        "Nếu bạn không yêu cầu, hãy bỏ qua email này. Mật khẩu hiện tại vẫn giữ nguyên.\n\n"
        f"{settings.PRODUCT_NAME}"
    )
    try:
        send_mail(
            subject=f"[{settings.PRODUCT_NAME}] Đặt lại mật khẩu",
            message=message,
            from_email=None,  # DEFAULT_FROM_EMAIL
            recipient_list=[user.email],
            fail_silently=False,
        )
    except Exception:  # noqa: BLE001 - never tell the caller; the audit log keeps the trace
        logger.warning("Could not send password reset e-mail to user %s", user.pk)
        return False
    return True


class PasswordResetRequestView(APIView):
    """Public: e-mail a reset link. Same answer whether or not the e-mail is known."""

    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []
    throttle_classes = [ScopedRateThrottle, PasswordResetEmailThrottle]
    throttle_scope = "auth_password_reset"

    @extend_schema(request=PasswordResetRequestSerializer, responses={200: None})
    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = _normalize_email(serializer.validated_data["email"])
        users = _eligible_users(email)
        for user in users:
            sent = _send_reset_email(request, user)
            log_action(
                "auth.password_reset_requested",
                tenant=user.tenant,
                user=user,
                obj=user,
                changes={"email_sent": sent},
                request=request,
            )
        if not users:
            log_action(
                "auth.password_reset_unknown_email",
                changes={"email_hash": hashlib.sha256(email.encode()).hexdigest()[:16]},
                request=request,
            )
        return Response({"detail": GENERIC_REQUEST_MESSAGE})


class PasswordResetConfirmView(APIView):
    """Public: check the one-time token and set the new password."""

    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_password_reset_confirm"

    @extend_schema(request=PasswordResetConfirmSerializer, responses={200: None})
    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = _user_from_uid(data["uid"])
        if user is None or not default_token_generator.check_token(user, data["token"]):
            return Response({"detail": INVALID_LINK_MESSAGE}, status=400)
        try:
            validate_password(data["new_password"], user=user)
        except Exception as exc:  # django ValidationError -> DRF 400
            raise serializers.ValidationError({"new_password": list(exc.messages)}) from exc
        with transaction.atomic():
            user.set_password(data["new_password"])
            user.save(update_fields=["password"])
            revoked = revoke_refresh_tokens(user)
        log_action(
            "auth.password_reset_done",
            tenant=user.tenant,
            user=user,
            obj=user,
            changes={"sessions_revoked": revoked},
            request=request,
        )
        return Response({"detail": "Đã đặt mật khẩu mới. Bạn có thể đăng nhập."})


def revoke_refresh_tokens(user) -> int:
    """Log the account out everywhere: old sessions must not survive a password reset."""
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

    outstanding = OutstandingToken.objects.filter(user=user).exclude(blacklistedtoken__isnull=False)
    count = 0
    for token in outstanding:
        BlacklistedToken.objects.get_or_create(token=token)
        count += 1
    return count
