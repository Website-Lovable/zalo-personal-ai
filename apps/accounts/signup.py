"""Self-service signup: pricing catalog, register, e-mail verification, upgrade requests.

Flow (like signing up for a SaaS such as Claude):
1. GET  /api/auth/plans/            public price list + whether signup is open.
2. POST /api/auth/register/         creates a tenant (always on the free Base tier) + its owner.
   With SIGNUP_EMAIL_VERIFICATION the owner stays inactive and gets a link by e-mail.
3. POST /api/auth/register/verify/  {token} from that link: activates the owner, returns JWTs.
4. POST /api/auth/register/resend/  {email}: new link; same answer whether the e-mail is known.
5. POST /api/plan/upgrade-request/  {tier}: owner asks for Pro / Enterprise.

Choosing Pro / Enterprise at signup never changes the tier by itself: it is recorded as
tenant.settings["signup"]["requested_tier"], audited, and e-mailed to the operator
(SIGNUP_NOTIFY_EMAILS). With BILLING_ENABLED the owner can then pay online (apps/billing,
OnePay) and the tier switches on payment; otherwise the operator switches it after payment.
"""

import hashlib
import ipaddress
import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import password_validation
from django.core import signing
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify
from drf_spectacular.openapi import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import generics, permissions, serializers
from rest_framework.exceptions import NotFound, Throttled, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle, SimpleRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from apps.affiliate.services import attribute_signup
from apps.billing.platform import free_days, trial_days
from apps.billing.services import sepay_available
from apps.billing.trial import start_for_new_signup
from apps.billing.trial_claims import normalize_phone
from common.audit import client_ip, log_action
from common.limits import PAID_TIERS, TIER_DISPLAY, plan_catalog
from common.models import AuditLog
from common.tenancy import get_request_tenant

from .models import Tenant, User
from .rbac import IsTenantMember, RolePermission

logger = logging.getLogger(__name__)

VERIFY_SALT = "zalo-ai.signup-verify"
TIER_CODES = ("basic", "pro", "enterprise")
GENERIC_RESEND_MESSAGE = (
    "Nếu email này thuộc một tài khoản đang chờ xác minh, chúng tôi đã gửi lại liên kết kích "
    "hoạt. Vui lòng kiểm tra hộp thư (kể cả thư rác)."
)
INVALID_VERIFY_MESSAGE = "Liên kết xác minh không hợp lệ hoặc đã hết hạn."
DELETED_ACCOUNT_MESSAGE = (
    "Tài khoản này đã bị xóa khỏi hệ thống. Vui lòng đăng ký lại (có thể dùng lại email "
    "và tên đăng nhập cũ)."
)


def _normalize_email(value) -> str:
    return str(value or "").strip().lower()[:254]


def _signup_info(tenant) -> dict:
    return dict((tenant.settings or {}).get("signup") or {})


def is_pending_verification(user) -> bool:
    """True for a self-signup owner who has not clicked the e-mail link yet."""
    if user.is_active or user.role != User.Role.OWNER or user.tenant_id is None:
        return False
    info = _signup_info(user.tenant)
    return info.get("source") == "self_signup" and not info.get("email_verified_at")


# --- E-mail ------------------------------------------------------------------------------


def make_verify_token(user) -> str:
    return signing.dumps({"u": user.pk, "e": _normalize_email(user.email)}, salt=VERIFY_SALT)


def build_verify_url(request, user) -> str:
    path = f"/app/#/verify-email/{make_verify_token(user)}"
    base_url = (settings.PUBLIC_BASE_URL or "").rstrip("/")
    if base_url:
        return f"{base_url}{path}"
    return request.build_absolute_uri(path)


def _send(subject: str, message: str, recipients: list[str]) -> bool:
    if not recipients:
        return False
    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=None,  # DEFAULT_FROM_EMAIL
            recipient_list=recipients,
            fail_silently=False,
        )
    except Exception:  # noqa: BLE001 - signup must not fail because SMTP is down
        logger.warning("Could not send signup e-mail %r", subject)
        return False
    return True


def send_verify_email(request, user) -> bool:
    hours = settings.SIGNUP_VERIFY_TIMEOUT // 3600
    name = user.get_full_name() or user.username
    message = (
        f"Xin chào {name},\n\n"
        f"Cảm ơn bạn đã đăng ký {settings.PRODUCT_NAME} "
        f"(doanh nghiệp: {user.tenant.name}, tên đăng nhập: {user.username}).\n\n"
        f"Bấm vào liên kết sau để kích hoạt tài khoản (hiệu lực {hours} giờ):\n"
        f"{build_verify_url(request, user)}\n\n"
        "Nếu bạn không đăng ký, hãy bỏ qua email này.\n\n"
        f"{settings.PRODUCT_NAME}"
    )
    return _send(f"[{settings.PRODUCT_NAME}] Kích hoạt tài khoản", message, [user.email])


def notify_operator(subject: str, lines: list[str]) -> bool:
    return _send(
        f"[{settings.PRODUCT_NAME}] {subject}",
        "\n".join(lines),
        list(settings.SIGNUP_NOTIFY_EMAILS),
    )


def _notify_upgrade(tenant, user, tier: str, origin: str) -> bool:
    return notify_operator(
        f"Yêu cầu nâng cấp gói {TIER_DISPLAY[tier]}: {tenant.name}",
        [
            f"Doanh nghiệp: {tenant.name} (tenant #{tenant.pk}, {tenant.slug})",
            f"Gói hiện tại: {TIER_DISPLAY.get(tenant.subscription_tier, tenant.subscription_tier)}",
            f"Gói yêu cầu: {TIER_DISPLAY[tier]}",
            f"Người yêu cầu: {user.get_full_name() or user.username} ({user.username})",
            f"Email: {user.email or '-'}  Điện thoại: {user.phone or '-'}",
            f"Nguồn: {origin}",
            "",
            "Liên hệ khách để thu phí, sau đó đổi gói trong Operator Console.",
        ],
    )


# --- Abuse limits -----------------------------------------------------------------------


def signup_blocked_reason(request) -> str:
    """Why no further account may be created right now ("" = go ahead).

    Counts accounts actually created (DRF's throttle only counts requests, per address).
    Two caps: all self-signups in the last hour, and accounts from one address in 24 hours.
    The second needs a public address: behind a proxy that is not configured
    (TRUSTED_PROXY_COUNT) everyone shows up as one private IP, and capping that would close
    signup for every customer at once.
    """
    now = timezone.now()
    cap = settings.SIGNUP_MAX_PER_HOUR
    if cap > 0:
        recent = Tenant.objects.filter(
            created_at__gte=now - timedelta(hours=1), settings__signup__source="self_signup"
        ).count()
        if recent >= cap:
            return "Đang có quá nhiều lượt đăng ký. Vui lòng thử lại sau một giờ."
    cap = settings.SIGNUP_MAX_PER_IP_PER_DAY
    ip = client_ip(request)
    if cap > 0 and ip and _is_public_ip(ip):
        made = AuditLog.objects.filter(
            action="tenant.registered", ip_address=ip, timestamp__gte=now - timedelta(hours=24)
        ).count()
        if made >= cap:
            return (
                "Mạng này đã tạo đủ số tài khoản cho phép trong 24 giờ. "
                "Vui lòng thử lại vào ngày mai hoặc liên hệ chúng tôi."
            )
    return ""


def _is_public_ip(value: str) -> bool:
    try:
        return ipaddress.ip_address(value).is_global
    except ValueError:
        return False


# --- Serializers -------------------------------------------------------------------------


class RegisterSerializer(serializers.Serializer):
    """Self-service signup: creates a tenant on the free Base tier and its owner user."""

    tenant_name = serializers.CharField(max_length=255)
    full_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    username = serializers.RegexField(
        r"^[\w.@+-]+\Z",
        max_length=150,
        error_messages={"invalid": "Chỉ dùng chữ, số và các ký tự . @ + - _ (không dấu cách)."},
    )
    email = serializers.EmailField(max_length=254)
    phone = serializers.RegexField(
        r"^\+?[0-9 .-]{8,20}\Z",
        error_messages={
            "invalid": "Số điện thoại không hợp lệ.",
            "required": "Vui lòng nhập số điện thoại.",
            "blank": "Vui lòng nhập số điện thoại.",
        },
    )
    ref = serializers.CharField(max_length=20, required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, min_length=8, max_length=128)
    plan = serializers.ChoiceField(choices=TIER_CODES, default="basic")
    accept_terms = serializers.BooleanField()

    def validate_phone(self, value):
        if not normalize_phone(value):
            raise serializers.ValidationError("Số điện thoại không hợp lệ.")
        return value

    def validate_username(self, value):
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("Tên đăng nhập đã tồn tại.")
        return value

    def validate_email(self, value):
        value = _normalize_email(value)
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                "Email này đã được dùng. Hãy đăng nhập hoặc dùng chức năng Quên mật khẩu."
            )
        return value

    def validate_password(self, value):
        password_validation.validate_password(value)
        return value

    def validate_accept_terms(self, value):
        if not value:
            raise serializers.ValidationError("Bạn cần đồng ý với điều khoản sử dụng.")
        return value

    @staticmethod
    def _unique_slug(name: str) -> str:
        base = slugify(name)[:40] or "tenant"
        slug, n = base, 1
        while Tenant.objects.filter(slug=slug).exists():
            n += 1
            slug = f"{base}-{n}"
        return slug

    @transaction.atomic
    def create(self, validated_data):
        request = self.context.get("request")
        verify = settings.SIGNUP_EMAIL_VERIFICATION
        plan = validated_data.get("plan", "basic")
        now = timezone.now().isoformat()
        tenant = Tenant.objects.create(
            name=validated_data["tenant_name"],
            slug=self._unique_slug(validated_data["tenant_name"]),
            # Always start free; a paid tier is switched on by the operator after payment.
            subscription_tier=Tenant.Tier.BASIC,
            settings={
                "signup": {
                    "source": "self_signup",
                    "requested_tier": plan if plan in PAID_TIERS else None,
                    "accepted_terms_at": now,
                    "email_verified_at": None if verify else now,
                }
            },
        )
        first, _, last = validated_data.get("full_name", "").strip().partition(" ")
        user = User(
            username=validated_data["username"],
            email=validated_data["email"],
            first_name=first[:150],
            last_name=last[:150],
            phone=validated_data["phone"].strip(),
            tenant=tenant,
            role=User.Role.OWNER,
            is_active=not verify,
        )
        user.set_password(validated_data["password"])
        user.save()
        # A wrong or old referral code never blocks a signup, it just credits nobody.
        attribute_signup(tenant, user, validated_data.get("ref", ""))
        log_action(
            "tenant.registered",
            tenant=tenant,
            user=user,
            obj=tenant,
            changes={"requested_tier": plan, "email_verification": verify},
            request=request,
        )
        if plan in PAID_TIERS:
            log_action(
                "tenant.upgrade_requested",
                tenant=tenant,
                user=user,
                obj=tenant,
                changes={"tier": plan, "origin": "signup"},
                request=request,
            )
        if not verify:
            start_for_new_signup(tenant, user=user, request=request)
        # E-mails only after the transaction commits, so a rollback never sends a dead link.
        transaction.on_commit(lambda: self._after_commit(request, user, plan, verify))
        return user

    @staticmethod
    def _after_commit(request, user, plan, verify):
        if verify:
            sent = send_verify_email(request, user)
            log_action(
                "auth.signup_verify_sent",
                tenant=user.tenant,
                user=user,
                obj=user,
                changes={"email_sent": sent},
            )
        notify_operator(
            f"Khách đăng ký mới: {user.tenant.name}",
            [
                f"Doanh nghiệp: {user.tenant.name} (tenant #{user.tenant_id})",
                f"Tên đăng nhập: {user.username}",
                f"Email: {user.email}  Điện thoại: {user.phone or '-'}",
                f"Gói chọn khi đăng ký: {TIER_DISPLAY[plan]} (chưa trả phí)",
            ],
        )
        if plan in PAID_TIERS:
            _notify_upgrade(user.tenant, user, plan, "đăng ký mới")

    def to_representation(self, user):
        from .serializers import TenantSerializer, UserSerializer

        if not user.is_active:
            return {
                "verification_required": True,
                "email": user.email,
                "detail": (
                    f"Đã tạo tài khoản. Chúng tôi đã gửi liên kết kích hoạt tới {user.email}. "
                    "Vui lòng mở email và bấm vào liên kết để bắt đầu sử dụng."
                ),
            }
        refresh = RefreshToken.for_user(user)
        return {
            "verification_required": False,
            "user": UserSerializer(user).data,
            "tenant": TenantSerializer(user.tenant).data,
            "access": str(refresh.access_token),
            "refresh": str(refresh),
        }


class VerifySerializer(serializers.Serializer):
    token = serializers.CharField(max_length=512)


class ResendSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)


class UpgradeRequestSerializer(serializers.Serializer):
    tier = serializers.ChoiceField(choices=PAID_TIERS)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True)


# --- Views -------------------------------------------------------------------------------


class PlansView(APIView):
    """Public price list and whether self-signup is open."""

    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        return Response(
            {
                "signup_enabled": settings.SELF_SIGNUP_ENABLED,
                "email_verification": settings.SIGNUP_EMAIL_VERIFICATION,
                # True only when a real customer can really pay: while the gateway runs on the
                # OnePay sandbox, only the test tenants can check out.
                "online_payment": settings.BILLING_ENABLED and settings.ONEPAY_MODE == "live",
                # SePay bank transfer (VietQR): real money, no sandbox mode, and it settles
                # itself through the webhook — so the public price list may promise it even
                # while OnePay is still sandbox-gated (fixed 29/12: the price list used to
                # say "we will contact you" although SePay was already live).
                "sepay_payment": sepay_available(None)[0],
                "plans": plan_catalog(),
                "free_days": free_days(),
                "trial": {
                    "days": trial_days(),
                    "tier": settings.SIGNUP_TRIAL_TIER,
                    "tier_name": TIER_DISPLAY[settings.SIGNUP_TRIAL_TIER],
                },
                "support": {"email": settings.SUPPORT_EMAIL, "phone": settings.SUPPORT_PHONE},
            }
        )


class RegisterView(generics.CreateAPIView):
    serializer_class = RegisterSerializer
    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []
    # Brute force / signup spam protection (Phase 5 security review, finding S1).
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_register"

    def create(self, request, *args, **kwargs):
        # Closed by default: tenants are created by the operator, users join by invitation.
        if not settings.SELF_SIGNUP_ENABLED:
            raise NotFound()
        if reason := signup_blocked_reason(request):
            raise Throttled(detail=reason)
        return super().create(request, *args, **kwargs)


class VerifyEmailView(APIView):
    """Activate a self-signup owner from the e-mailed link; logs them in."""

    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_signup_verify"

    @extend_schema(request=VerifySerializer, responses={200: OpenApiTypes.OBJECT})
    def post(self, request):
        serializer = VerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            payload = signing.loads(
                serializer.validated_data["token"],
                salt=VERIFY_SALT,
                max_age=settings.SIGNUP_VERIFY_TIMEOUT,
            )
            user = User.objects.select_related("tenant").get(pk=int(payload["u"]))
        except User.DoesNotExist:
            # Genuine signed link, but the operator deleted the account / tenant since.
            raise ValidationError({"detail": DELETED_ACCOUNT_MESSAGE, "code": "deleted"}) from None
        except (signing.BadSignature, KeyError, TypeError, ValueError):
            raise ValidationError({"detail": INVALID_VERIFY_MESSAGE}) from None
        if _normalize_email(user.email) != payload.get("e"):
            raise ValidationError({"detail": INVALID_VERIFY_MESSAGE})
        if not is_pending_verification(user):
            # Already used, or the account was deactivated later: never reactivate it here.
            if user.is_active:
                return Response(
                    {"detail": "Tài khoản đã được kích hoạt. Bạn có thể đăng nhập."},
                    status=409,
                )
            raise ValidationError({"detail": INVALID_VERIFY_MESSAGE})
        if not user.tenant.is_active:
            raise ValidationError({"detail": "Tài khoản doanh nghiệp này đang bị khóa."})
        with transaction.atomic():
            tenant = Tenant.objects.select_for_update().get(pk=user.tenant_id)
            info = _signup_info(tenant)
            info["email_verified_at"] = timezone.now().isoformat()
            tenant.settings = {**(tenant.settings or {}), "signup": info}
            tenant.save(update_fields=["settings", "updated_at"])
            user.is_active = True
            user.save(update_fields=["is_active"])
        log_action("auth.signup_verified", tenant=tenant, user=user, obj=user, request=request)
        # The trial clock starts when the account becomes usable, not when the form was sent.
        start_for_new_signup(tenant, user=user, request=request)
        refresh = RefreshToken.for_user(user)
        # The plan picked on the signup form must survive the e-mail link: without this the
        # buyer landed on the dashboard and their choice was nowhere to be seen (bug 29/12).
        requested = info.get("requested_tier")
        return Response(
            {
                "detail": "Đã kích hoạt tài khoản.",
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                "requested_tier": requested if requested in PAID_TIERS else None,
                "requested_tier_name": TIER_DISPLAY[requested] if requested in PAID_TIERS else "",
            }
        )


class ResendEmailThrottle(SimpleRateThrottle):
    """Limit resends per target e-mail, whichever IP they come from."""

    scope = "auth_signup_resend_email"

    def get_cache_key(self, request, view):
        email = _normalize_email(getattr(request, "data", {}).get("email"))
        if not email:
            return None
        digest = hashlib.sha256(email.encode()).hexdigest()
        return self.cache_format % {"scope": self.scope, "ident": digest}


class ResendVerifyView(APIView):
    """Send a fresh activation link. Same answer whether or not the e-mail is known."""

    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []
    throttle_classes = [ScopedRateThrottle, ResendEmailThrottle]
    throttle_scope = "auth_signup_resend"

    @extend_schema(request=ResendSerializer, responses={200: OpenApiTypes.OBJECT})
    def post(self, request):
        serializer = ResendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = _normalize_email(serializer.validated_data["email"])
        users = User.objects.select_related("tenant").filter(email__iexact=email, is_active=False)
        for user in users:
            if is_pending_verification(user) and user.tenant.is_active:
                sent = send_verify_email(request, user)
                log_action(
                    "auth.signup_verify_sent",
                    tenant=user.tenant,
                    user=user,
                    obj=user,
                    changes={"email_sent": sent, "resend": True},
                    request=request,
                )
        return Response({"detail": GENERIC_RESEND_MESSAGE})


class UpgradeRequestView(APIView):
    """Owner asks to move to Pro / Enterprise. Recorded and e-mailed; tier is not changed."""

    permission_classes = [IsTenantMember, RolePermission]
    read_role = "owner"
    write_role = "owner"
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "plan_upgrade_request"

    @extend_schema(request=UpgradeRequestSerializer, responses={200: OpenApiTypes.OBJECT})
    def post(self, request):
        serializer = UpgradeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tier = serializer.validated_data["tier"]
        tenant = get_request_tenant(request)
        if tenant.subscription_tier == tier:
            raise ValidationError({"tier": [f"Bạn đang dùng gói {TIER_DISPLAY[tier]}."]})
        with transaction.atomic():
            tenant = Tenant.objects.select_for_update().get(pk=tenant.pk)
            info = _signup_info(tenant)
            info["requested_tier"] = tier
            info["upgrade_requested_at"] = timezone.now().isoformat()
            tenant.settings = {**(tenant.settings or {}), "signup": info}
            tenant.save(update_fields=["settings", "updated_at"])
        log_action(
            "tenant.upgrade_requested",
            tenant=tenant,
            obj=tenant,
            changes={
                "tier": tier,
                "origin": "account",
                "note": serializer.validated_data.get("note", ""),
            },
            request=request,
        )
        _notify_upgrade(tenant, request.user, tier, "trang Tài khoản")
        return Response(
            {
                "requested_tier": tier,
                "detail": (
                    f"Đã gửi yêu cầu nâng cấp lên gói {TIER_DISPLAY[tier]}. Chúng tôi sẽ liên hệ "
                    "để hướng dẫn thanh toán. Gói mới có hiệu lực ngay sau khi xác nhận thanh toán."
                ),
            }
        )
