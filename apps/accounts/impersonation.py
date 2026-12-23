"""Platform staff "view as customer" (xem với tư cách khách), read-only.

Why: the operator sometimes has to see exactly what one customer's admin UI shows (a broken
screen, an empty list, the plan page) without asking that customer for their password and
without ever changing their password.

How it works
- ``POST /api/operator/tenants/<pk>/impersonate/`` (Django staff only) mints a SHORT-LIVED
  access token for that tenant's owner account carrying the claim ``imp_by`` = the staff
  user's id. No refresh token is issued, so the session cannot be extended: when it expires
  the browser falls back to the staff account.
- ``ImpersonationMiddleware`` below refuses every unsafe HTTP method (POST/PUT/PATCH/DELETE)
  made with such a token, whatever the view's own permissions are. That is the read-only
  guarantee: nothing can be sent to Zalo, changed, deleted or paid for in this mode, because
  every write in this project goes through an unsafe method.
- Entering and leaving is written to the audit log (operator.impersonation_started / _ended).

Never used to log in "as" a platform admin: the mint endpoint refuses any target account that
is ``is_staff`` or ``is_superuser``.
"""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.http import JsonResponse
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import AccessToken

# JWT claims added to an impersonation access token.
ACTOR_CLAIM = "imp_by"  # staff user id
ACTOR_NAME_CLAIM = "imp_by_username"

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# The only unsafe request allowed while viewing as a customer: leaving the mode (it writes the
# audit entry and nothing else).
UNSAFE_ALLOWLIST = frozenset({"/api/operator/impersonate/exit/"})

READ_ONLY_MESSAGE = (
    "Đang xem với tư cách khách (chỉ đọc). Thao tác này bị chặn: không gửi tin, không đổi "
    "cài đặt, không xóa, không thanh toán. Bấm “Thoát” để quay lại tài khoản của bạn."
)


def session_minutes() -> int:
    return int(getattr(settings, "IMPERSONATION_MINUTES", 30))


def issue_token(target, actor) -> AccessToken:
    """A read-only access token for ``target``, stamped with who asked for it."""
    token = AccessToken.for_user(target)
    token.set_exp(lifetime=timedelta(minutes=session_minutes()))
    token[ACTOR_CLAIM] = actor.pk
    token[ACTOR_NAME_CLAIM] = actor.username
    return token


def _bearer(request) -> str:
    header = request.META.get("HTTP_AUTHORIZATION", "")
    return header[7:].strip() if header.startswith("Bearer ") else ""


def claims(request) -> dict | None:
    """``{"by": id, "by_username": name}`` when this request carries an impersonation token.

    Reads the signed token payload only (no database query); an invalid or expired token is
    treated as "not impersonating" and DRF answers 401 for it as usual.
    """
    cached = getattr(request, "_impersonation_claims", False)
    if cached is not False:
        return cached
    result = None
    raw = _bearer(request)
    if raw:
        try:
            token = AccessToken(raw)
        except (InvalidToken, TokenError):
            token = None
        if token is not None and token.get(ACTOR_CLAIM):
            result = {
                "by": token.get(ACTOR_CLAIM),
                "by_username": token.get(ACTOR_NAME_CLAIM) or "",
            }
    request._impersonation_claims = result
    return result


class ImpersonationMiddleware:
    """Read-only enforcement for "view as customer" tokens (defence at the only choke point
    every request passes through, so no view can opt out by mistake)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method not in SAFE_METHODS and claims(request) is not None:
            if request.path not in UNSAFE_ALLOWLIST:
                return JsonResponse({"detail": READ_ONLY_MESSAGE}, status=403)
        return self.get_response(request)
