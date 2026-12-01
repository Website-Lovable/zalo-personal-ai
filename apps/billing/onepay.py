"""OnePay payment gateway: build the signed redirect URL and verify OnePay's replies.

Flow (same as aiva.vn/bang-gia): we redirect the buyer to OnePay's hosted page, where they
choose Apple Pay / card / Google Pay / Samsung Pay / ATM-bank account / QR. OnePay then
1. redirects the buyer's browser back to vpc_ReturnURL, and
2. calls our IPN URL server-to-server (registered with OnePay), which must answer
   ``responsecode=1&desc=confirm-success``.
Both carry the same signed parameters; whichever arrives first settles the order.

Signature (OnePay "vpc" spec): take every parameter whose name starts with ``vpc_`` or
``user_`` except vpc_SecureHash / vpc_SecureHashType, sort by name, join as ``k=v&k=v`` with
raw (not URL-encoded) values, HMAC-SHA256 with the hex-decoded merchant secret, uppercase hex.

We never see card data: OnePay handles the whole payment page.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from urllib.parse import urlencode

from django.conf import settings

# Public sandbox merchant published by OnePay for integration tests (no real money moves).
SANDBOX_MERCHANT = "TESTONEPAY"
SANDBOX_ACCESS_CODE = "6BEB2546"
SANDBOX_SECURE_SECRET = "6D0870CDE5F24F34F3915FB0045120DB"  # noqa: S105 - public test key
SANDBOX_PAYMENT_URL = "https://mtf.onepay.vn/paygate/vpcpay.op"
LIVE_PAYMENT_URL = "https://onepay.vn/paygate/vpcpay.op"

IPN_OK = "responsecode=1&desc=confirm-success"
IPN_BAD = "responsecode=0&desc=confirm-fail"

# vpc_TxnResponseCode -> message shown to the buyer (OnePay integration guide).
RESPONSE_MESSAGES = {
    "0": "Giao dịch thành công.",
    "1": "Ngân hàng từ chối giao dịch. Vui lòng liên hệ ngân hàng của bạn.",
    "3": "Lỗi cấu hình cổng thanh toán. Vui lòng liên hệ chúng tôi.",
    "4": "Lỗi kỹ thuật trong quá trình thanh toán. Vui lòng thử lại.",
    "5": "Số tiền không hợp lệ.",
    "6": "Loại tiền tệ không hợp lệ.",
    "7": "Ngân hàng từ chối giao dịch.",
    "8": "Số thẻ không đúng.",
    "9": "Tên chủ thẻ không đúng.",
    "10": "Thẻ hết hạn hoặc đã bị khóa.",
    "11": "Thẻ chưa đăng ký dịch vụ thanh toán trực tuyến.",
    "12": "Ngày phát hành hoặc hết hạn của thẻ không đúng.",
    "13": "Số tiền vượt hạn mức của thẻ / tài khoản.",
    "21": "Tài khoản không đủ số dư.",
    "22": "Thông tin tài khoản không hợp lệ.",
    "23": "Tài khoản bị khóa.",
    "24": "Thông tin thẻ không đúng.",
    "25": "Mã OTP không đúng.",
    "99": "Bạn đã hủy giao dịch.",
    "253": "Hết thời gian thanh toán.",
}


def response_message(code: str) -> str:
    return RESPONSE_MESSAGES.get(str(code), f"Giao dịch không thành công (mã {code}).")


class OnePayConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class OnePayConfig:
    payment_url: str
    merchant: str
    access_code: str
    secure_secret: str
    sandbox: bool

    @classmethod
    def from_settings(cls) -> OnePayConfig:
        sandbox = settings.ONEPAY_MODE != "live"
        cfg = cls(
            payment_url=settings.ONEPAY_PAYMENT_URL
            or (SANDBOX_PAYMENT_URL if sandbox else LIVE_PAYMENT_URL),
            merchant=settings.ONEPAY_MERCHANT or (SANDBOX_MERCHANT if sandbox else ""),
            access_code=settings.ONEPAY_ACCESS_CODE or (SANDBOX_ACCESS_CODE if sandbox else ""),
            secure_secret=settings.ONEPAY_SECURE_SECRET
            or (SANDBOX_SECURE_SECRET if sandbox else ""),
            sandbox=sandbox,
        )
        if not (cfg.merchant and cfg.access_code and cfg.secure_secret):
            raise OnePayConfigError(
                "ONEPAY_MODE=live needs ONEPAY_MERCHANT, ONEPAY_ACCESS_CODE, ONEPAY_SECURE_SECRET"
            )
        try:
            bytes.fromhex(cfg.secure_secret)
        except ValueError as exc:
            raise OnePayConfigError("ONEPAY_SECURE_SECRET must be a hex string") from exc
        return cfg


def _signed_fields(params: dict) -> str:
    items = sorted(
        (str(k), str(v))
        for k, v in params.items()
        if str(k).startswith(("vpc_", "user_"))
        and k not in ("vpc_SecureHash", "vpc_SecureHashType")
        and v not in (None, "")
    )
    return "&".join(f"{k}={v}" for k, v in items)


def sign(params: dict, secure_secret: str) -> str:
    key = bytes.fromhex(secure_secret)
    return hmac.new(key, _signed_fields(params).encode("utf-8"), hashlib.sha256).hexdigest().upper()


def verify(params: dict, secure_secret: str) -> bool:
    received = str(params.get("vpc_SecureHash", "")).upper()
    if not received:
        return False
    return hmac.compare_digest(received, sign(params, secure_secret))


def build_payment_url(
    cfg: OnePayConfig,
    *,
    order_code: str,
    order_info: str,
    amount_vnd: int,
    return_url: str,
    again_url: str,
    client_ip: str,
    locale: str = "vn",
    title: str = "Tro ly Zalo AI",
) -> str:
    params = {
        "vpc_Version": "2",
        "vpc_Currency": "VND",
        "vpc_Command": "pay",
        "vpc_AccessCode": cfg.access_code,
        "vpc_Merchant": cfg.merchant,
        "vpc_Locale": locale,
        "vpc_ReturnURL": return_url,
        "vpc_MerchTxnRef": order_code,
        "vpc_OrderInfo": order_info[:34],
        "vpc_Amount": str(int(amount_vnd) * 100),  # OnePay wants the amount x100, no decimals
        "vpc_TicketNo": (client_ip or "127.0.0.1")[:15],
        "AgainLink": again_url[:64],
        "Title": title[:64],
    }
    params["vpc_SecureHash"] = sign(params, cfg.secure_secret)
    return f"{cfg.payment_url}?{urlencode(params)}"
