"""One free trial per person, remembered beyond the life of an account (see TrialClaim).

The identifiers are those of the tenant's owners: e-mail and phone number. Both are
normalised first, so "+84 912 345 678" and "0912.345.678" are the same phone, and
"ten+2@gmail.com" is not a new person.
"""

from __future__ import annotations

import re

from django.utils.crypto import salted_hmac

from apps.accounts.models import User

from .models import TrialClaim

SALT = "zalo-ai.trial-claim"


def normalize_email(value) -> str:
    local, sep, domain = str(value or "").strip().lower().partition("@")
    if not (local and sep and domain):
        return ""
    local = local.split("+", 1)[0]
    if domain in ("gmail.com", "googlemail.com"):
        local, domain = local.replace(".", ""), "gmail.com"
    return f"{local}@{domain}"


def normalize_phone(value) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    if digits.startswith("84") and len(digits) >= 11:
        digits = "0" + digits[2:]
    return digits if len(digits) >= 8 else ""


def _digest(kind: str, value: str) -> str:
    return salted_hmac(SALT, f"{kind}:{value}", algorithm="sha256").hexdigest()


def identifiers(tenant, user_model=User) -> list[tuple[str, str]]:
    """(kind, digest) of every owner of ``tenant`` (``user_model`` for data migrations)."""
    found = set()
    owners = user_model.objects.filter(tenant=tenant, role=User.Role.OWNER)
    for email, phone in owners.values_list("email", "phone"):
        if value := normalize_email(email):
            found.add((TrialClaim.Kind.EMAIL, _digest("email", value)))
        if value := normalize_phone(phone):
            found.add((TrialClaim.Kind.PHONE, _digest("phone", value)))
    return sorted(found)


def already_claimed(tenant) -> bool:
    return any(
        TrialClaim.objects.filter(kind=kind, digest=digest).exists()
        for kind, digest in identifiers(tenant)
    )


def record(tenant) -> None:
    for kind, digest in identifiers(tenant):
        TrialClaim.objects.get_or_create(kind=kind, digest=digest)
