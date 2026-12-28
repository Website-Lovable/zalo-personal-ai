"""SePay bank-transfer webhook: HMAC verification + automatic payment-code matching.

Flow: the buyer transfers to our own ACB account (linked in SePay's dashboard, we never see
the bank password), with the order's ``order_code`` as the transfer content, shown next to a
VietQR code. SePay watches the account and POSTs each matching transaction to our webhook,
signed with HMAC-SHA256. We look for the order_code inside the transfer content/description,
check the amount, and activate the plan the same way ``services._activate_plan`` does for
OnePay.

Signature (SePay HMAC-SHA256 webhook spec, https://developer.sepay.vn/en/sepay-webhooks/xac-thuc):
header ``X-SePay-Signature: sha256=<hex>`` over ``f"{timestamp}.{raw_body}"`` (``raw_body`` is
the exact bytes received, ``timestamp`` is ``X-SePay-Timestamp``, Unix seconds) using the
webhook's secret key. A timestamp more than 5 minutes off is rejected as a replay.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from dataclasses import dataclass
from urllib.parse import urlencode

from django.conf import settings

MAX_CLOCK_SKEW_SECONDS = 300

# Matches the order_code format minted by services._new_order_code(): "ZA" + 10-digit
# timestamp + 6 uppercase alphanumeric chars.
ORDER_CODE_RE = re.compile(r"ZA\d{10}[A-Z0-9]{6}")


class SePayConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class SePayConfig:
    bank_name: str
    bank_account: str
    bank_holder: str
    webhook_secret: str

    @classmethod
    def from_settings(cls) -> SePayConfig:
        cfg = cls(
            bank_name=settings.SEPAY_BANK_NAME,
            bank_account=settings.SEPAY_BANK_ACCOUNT,
            bank_holder=settings.SEPAY_BANK_HOLDER,
            webhook_secret=settings.SEPAY_WEBHOOK_SECRET,
        )
        if not (cfg.bank_account and cfg.webhook_secret):
            raise SePayConfigError(
                "SEPAY_ENABLED=true cần SEPAY_BANK_ACCOUNT và SEPAY_WEBHOOK_SECRET"
            )
        return cfg


def verify_signature(raw_body: bytes, timestamp: str, signature: str, secret: str) -> bool:
    """HMAC-SHA256 over "{timestamp}.{raw_body}"; rejects a missing/stale timestamp."""
    if not (timestamp and signature and secret):
        return False
    try:
        skew = abs(time.time() - int(timestamp))
    except ValueError:
        return False
    if skew > MAX_CLOCK_SKEW_SECONDS:
        return False
    expected = hmac.new(
        secret.encode("utf-8"), f"{timestamp}.".encode() + raw_body, hashlib.sha256
    ).hexdigest()
    received = signature.strip()
    if received.lower().startswith("sha256="):
        received = received[len("sha256=") :]
    return hmac.compare_digest(received.lower(), expected.lower())


def extract_order_code(*texts: str) -> str | None:
    """The order_code the bank's transfer memo carries, if any (banks may add their own
    prefix/suffix around whatever the buyer pasted, so this searches rather than matches)."""
    blob = " ".join(t or "" for t in texts).upper()
    match = ORDER_CODE_RE.search(blob)
    return match.group(0) if match else None


def qr_url(cfg: SePayConfig, *, amount_vnd: int, content: str) -> str:
    """A VietQR image (via SePay's qr.sepay.vn / vietqr.app) pre-filled with the amount and
    the order_code as transfer content, so the buyer only has to scan and confirm."""
    params = {
        "acc": cfg.bank_account,
        "bank": cfg.bank_name,
        "amount": str(int(amount_vnd)),
        "des": content,
        "template": "compact",
    }
    return f"https://qr.sepay.vn/img?{urlencode(params)}"
