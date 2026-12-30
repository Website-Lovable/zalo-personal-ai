"""Adapter interface between the core and the (to-be-approved) personal Zalo login library.

Nothing in this module talks to Zalo. ``SidecarAdapter`` forwards calls to a separate Node
process that wraps the login library approved by the project owner on 26/11/2026
(zca-js 2.4.0, MIT; Kickoff 3 #7). ``FakePersonalAdapter`` (``fake.py``) implements the same
interface for tests and local development.

Rules every adapter must follow:
- Login is by QR code only, scanned by the account owner on their own phone. No password,
  no cookie/IMEI import, no access to anyone else's account.
- The session is an opaque string; the core stores it encrypted (``Channel.session_data``)
  and never logs it.
- Signs that Zalo is restricting the account are raised as ``RestrictionDetected`` so the
  core can stop the channel at once.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime

from django.conf import settings


class LoginState:
    PENDING = "pending"  # QR shown, not scanned yet
    SCANNED = "scanned"  # scanned, waiting for the owner to confirm on the phone
    CONFIRMED = "confirmed"
    EXPIRED = "expired"
    FAILED = "failed"

    FINAL = {CONFIRMED, EXPIRED, FAILED}


@dataclass(frozen=True)
class LoginChallenge:
    login_id: str
    qr_image: str  # data URL (image/png;base64,...) the owner scans with the Zalo app
    expires_at: datetime


@dataclass(frozen=True)
class LoginStatus:
    state: str
    account_id: str = ""
    display_name: str = ""
    session: str = ""  # opaque; only set when state == CONFIRMED
    error: str = ""


@dataclass(frozen=True)
class AdapterSendResult:
    ok: bool
    message_id: str = ""
    error: str = ""
    #: Zalo đánh hai mã cho cùng một tin: ``message_id`` (mã máy chủ) và mã của máy gửi.
    #: Tin trích dẫn do Zalo gửi về mang mã thứ hai, nên phải lưu lại mới tra ngược được.
    cli_message_id: str = ""


class RestrictionDetected(Exception):
    """Zalo shows signs of restricting the account: stop the channel immediately.

    ``kind``: ``login_failed`` | ``session_expired`` | ``blocked`` | ``warning`` |
    ``account_changed`` | ``too_many_failures``.
    """

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind = kind
        self.detail = detail


class PersonalSessionAdapter(ABC):
    name: str = ""

    @abstractmethod
    def start_login(self, channel) -> LoginChallenge:
        """Create a QR login for this channel."""

    @abstractmethod
    def login_status(self, channel, login_id: str) -> LoginStatus:
        """Poll a QR login started with ``start_login``."""

    @abstractmethod
    def send_text(self, channel, thread_id: str, text: str) -> AdapterSendResult:
        """Send a 1-1 text message. Raise ``RestrictionDetected`` on restriction signs."""

    @abstractmethod
    def logout(self, channel) -> None:
        """End the session on the sidecar (best effort)."""

    def typing(self, channel, thread_id: str) -> None:
        """Show a real "typing..." indicator before a reply (cosmetic, best effort)."""
        return None

    def react(self, channel, thread_id: str, msg_id: str, cli_msg_id: str, icon: str) -> bool:
        """Drop a reaction (heart, haha...) on the contact's message (cosmetic, best effort)."""
        return False

    def send_sticker(self, channel, thread_id: str, keyword: str) -> str:
        """Send the first Zalo sticker found for ``keyword``. Returns its message id or ""."""
        return ""

    def accept_friend(self, channel, user_id: str) -> bool:
        """Đồng ý một lời mời kết bạn (khách trong nhóm chủ động kết bạn để nhận quà)."""
        return False

    def send_file(self, channel, thread_id: str, data: bytes, filename: str) -> str:
        """Send a file (a recorded song, ``apps.music``) 1-1. Returns its message id or ""."""
        return ""

    def ensure_session(self, channel) -> str:
        """Make sure a live session is attached for ``channel`` (keep-alive).

        Returns ``"live"`` (nothing to do), ``"restored"`` (re-attached from the stored
        session) or ``"unsupported"`` (this adapter cannot tell). Raises
        ``RestrictionDetected`` when the stored session no longer works.
        """
        return "unsupported"

    def send_image(self, channel, thread_id, jpeg, width, height) -> str:
        import base64

        path = f"/v1/sessions/{self._key(channel)}/image"
        payload = {
            "thread_id": thread_id,
            "image": base64.b64encode(jpeg).decode(),
            "width": int(width),
            "height": int(height),
        }
        status, data = self._request("POST", path, payload)
        if status == 409 and (data or {}).get("error") == "no_session":
            self._restore(channel)
            status, data = self._request("POST", path, payload)
        data = data or {}
        if data.get("restriction"):
            raise RestrictionDetected(str(data["restriction"]), str(data.get("error", "")))
        return str(data.get("message_id") or "") if data.get("ok") else ""

    def set_group_allowlist(self, channel, group_ids: list[str]) -> None:
        """Tell the sidecar which groups of ``channel`` may forward content (``apps.groups``).
        Replaces the whole list; a group left out stops being forwarded. Best effort.
        """
        return None

    def send_group_text(
        self,
        channel,
        group_id: str,
        text: str,
        *,
        mention_uid: str = "",
        mention_name: str = "",
        quote_msg_id: str = "",
        quote_cli_msg_id: str = "",
        quote_from_id: str = "",
        quote_text: str = "",
        quote_ts_ms: int = 0,
        mentions: list[dict] | None = None,
    ) -> AdapterSendResult:
        """Reply in a group, @-mentioning the person who asked. Raise ``RestrictionDetected``
        on restriction signs, same as ``send_text``."""
        return AdapterSendResult(ok=False, error="unsupported")

    def list_groups(self, channel) -> list[dict]:
        """The owner's full group list from Zalo itself (``apps.groups`` sync), not only the
        groups that have already sent a message. Each item: ``group_id``, ``name``,
        ``member_count``. Raise ``SidecarError`` if the sidecar could not be reached."""
        return []


class SidecarError(Exception):
    """The sidecar could not be reached or answered with an unexpected response."""


class SidecarStandby(SidecarError):
    """Two-machine mode: this machine's sidecar is on standby (another machine is active).
    Temporary by nature: never a restriction sign, never counted as a failed send."""


#: A closed socket is normal for a minute while the sidecar reopens it. A healthy one hears
#: from Zalo every probe (2 min), so closed and silent this long means messages are not coming.
DEAD_SOCKET_SECONDS = 5 * 60


def _socket_dead(state: dict) -> bool:
    if state.get("connected") is not False:
        return False
    try:
        last = datetime.fromisoformat(str(state.get("last_alive_at")).replace("Z", "+00:00"))
    except ValueError:
        return False  # never heard yet (just attached): the socket may still be opening
    return (datetime.now(UTC) - last).total_seconds() > DEAD_SOCKET_SECONDS


class SidecarAdapter(PersonalSessionAdapter):
    """Talks to the Node sidecar (``sidecar/zalo-personal``, zca-js 2.4.0) over HTTP.

    Every request is signed like the sidecar's events: HMAC-SHA256 of
    ``"<timestamp>.<body>"`` with ``ZALO_PERSONAL_SIDECAR_SECRET``. The sidecar keeps live
    sessions in memory only; after a restart the adapter restores a session from the
    encrypted copy in ``Channel.session_data``.
    """

    name = "sidecar"

    def _request(
        self, method: str, path: str, payload: dict | None = None, timeout: float | None = None
    ):
        import json
        import time

        import httpx

        from ..http import http_client
        from .provider import SIGNATURE_HEADER, TIMESTAMP_HEADER, sign

        base = settings.ZALO_PERSONAL_SIDECAR_URL.rstrip("/")
        secret = settings.ZALO_PERSONAL_SIDECAR_SECRET
        if not (base and secret):
            raise SidecarError("ZALO_PERSONAL_SIDECAR_URL / ZALO_PERSONAL_SIDECAR_SECRET not set")
        body = json.dumps(payload or {}, separators=(",", ":")).encode()
        timestamp = str(int(time.time()))
        headers = {
            "Content-Type": "application/json",
            TIMESTAMP_HEADER: timestamp,
            SIGNATURE_HEADER: sign(secret, timestamp, body),
        }
        try:
            with http_client() as client:
                extra = {"timeout": timeout} if timeout else {}
                response = client.request(
                    method, f"{base}{path}", content=body, headers=headers, **extra
                )
        except httpx.HTTPError as exc:
            raise SidecarError(f"sidecar unreachable: {exc.__class__.__name__}") from exc
        try:
            data = response.json()
        except ValueError as exc:
            raise SidecarError(f"sidecar returned HTTP {response.status_code}") from exc
        data = data if isinstance(data, dict) else {}
        if response.status_code == 409 and data.get("error") == "standby":
            # Must not reach _restore(): it would read this as an expired session and stop
            # the channel.
            raise SidecarStandby("sidecar on standby (another machine is active)")
        return response.status_code, data

    @staticmethod
    def _key(channel) -> str:
        return str(channel.webhook_key)

    def start_login(self, channel) -> LoginChallenge:
        status, data = self._request("POST", f"/v1/sessions/{self._key(channel)}/login")
        if status != 200 or not data.get("login_id"):
            raise SidecarError(f"login start failed: {data.get('error', status)}")
        return LoginChallenge(
            login_id=str(data["login_id"]),
            qr_image=str(data.get("qr_image", "")),
            expires_at=datetime.fromisoformat(str(data["expires_at"]).replace("Z", "+00:00")),
        )

    def login_status(self, channel, login_id: str) -> LoginStatus:
        status, data = self._request(
            "POST", f"/v1/sessions/{self._key(channel)}/login/{login_id}/status"
        )
        if status == 404:
            return LoginStatus(state=LoginState.EXPIRED)
        if status != 200:
            raise SidecarError(f"login status failed: {data.get('error', status)}")
        return LoginStatus(
            state=str(data.get("state", LoginState.FAILED)),
            account_id=str(data.get("account_id", "")),
            display_name=str(data.get("display_name", "")),
            session=str(data.get("session", "")),
            error=str(data.get("error", "")),
        )

    def _restore(self, channel):
        if not channel.session_data:
            raise RestrictionDetected("session_expired", "no stored session")
        status, data = self._request(
            "POST",
            f"/v1/sessions/{self._key(channel)}/restore",
            {"session": channel.session_data},
        )
        if status != 200 or not data.get("ok"):
            raise RestrictionDetected(
                str(data.get("restriction") or "session_expired"), str(data.get("error", ""))
            )
        known = (channel.config or {}).get("zalo_account_id")
        if known and data.get("account_id") and str(data["account_id"]) != known:
            raise RestrictionDetected("account_changed", "restored session is another account")

    def send_text(self, channel, thread_id: str, text: str) -> AdapterSendResult:
        path = f"/v1/sessions/{self._key(channel)}/send"
        payload = {"thread_id": thread_id, "text": text}
        status, data = self._request("POST", path, payload)
        if status == 409 and data.get("error") == "no_session":
            self._restore(channel)
            status, data = self._request("POST", path, payload)
        if data.get("restriction"):
            raise RestrictionDetected(str(data["restriction"]), str(data.get("error", "")))
        if status == 200 and data.get("ok"):
            return AdapterSendResult(
                ok=True,
                message_id=str(data.get("message_id", "")),
                cli_message_id=str(data.get("cli_message_id", "")),
            )
        return AdapterSendResult(ok=False, error=str(data.get("error") or f"HTTP {status}"))

    def ensure_session(self, channel) -> str:
        status, data = self._request("POST", f"/v1/sessions/{self._key(channel)}/state")
        if status == 404 and data.get("error") == "not_found":
            # Sidecar older than this keep-alive: its restore is not idempotent, so leave it
            # alone (sessions are then restored lazily on the next send, as before).
            return "unsupported"
        if status == 200 and data.get("live"):
            known = (channel.config or {}).get("zalo_account_id")
            if known and data.get("account_id") and str(data["account_id"]) != known:
                raise RestrictionDetected("account_changed", "live session is another account")
            return "live"
        self._restore(channel)
        return "restored"

    def session_live(self, channel) -> bool:
        """Read-only: does the sidecar hold a live session for this channel? (health page;
        unlike ``ensure_session`` this never restores anything). A session the sidecar still
        holds but whose socket has stayed closed counts as not live."""
        status, data = self._request("POST", f"/v1/sessions/{self._key(channel)}/state", timeout=3)
        return bool(status == 200 and data.get("live")) and not _socket_dead(data)

    def logout(self, channel) -> None:
        self._request("DELETE", f"/v1/sessions/{self._key(channel)}")

    def typing(self, channel, thread_id: str) -> None:
        try:
            self._request(
                "POST", f"/v1/sessions/{self._key(channel)}/typing", {"thread_id": thread_id}
            )
        except SidecarError:
            pass  # cosmetic only: never let this affect the actual send

    def react(self, channel, thread_id, msg_id, cli_msg_id, icon) -> bool:
        payload = {"thread_id": thread_id, "msg_id": msg_id, "cli_msg_id": cli_msg_id, "icon": icon}
        try:
            _, data = self._request("POST", f"/v1/sessions/{self._key(channel)}/react", payload)
        except SidecarError:
            return False
        return bool((data or {}).get("ok"))

    def accept_friend(self, channel, user_id: str) -> bool:
        try:
            _, data = self._request(
                "POST",
                f"/v1/sessions/{self._key(channel)}/friendAccept",
                {"user_id": str(user_id)},
            )
        except SidecarError:
            return False
        return bool((data or {}).get("ok"))

    def send_sticker(self, channel, thread_id, keyword) -> str:
        payload = {"thread_id": thread_id, "keyword": keyword}
        try:
            _, data = self._request("POST", f"/v1/sessions/{self._key(channel)}/sticker", payload)
        except SidecarError:
            return ""
        data = data or {}
        return str(data.get("message_id") or "") if data.get("ok") else ""

    def send_file(self, channel, thread_id, data, filename) -> str:
        import base64

        path = f"/v1/sessions/{self._key(channel)}/file"
        payload = {
            "thread_id": thread_id,
            "filename": filename,
            "data": base64.b64encode(data).decode(),
        }
        # Uploading a ~1 MB song to Zalo takes longer than a text send.
        status, data_ = self._request("POST", path, payload, timeout=90)
        if status == 409 and (data_ or {}).get("error") == "no_session":
            self._restore(channel)
            status, data_ = self._request("POST", path, payload, timeout=90)
        data_ = data_ or {}
        if data_.get("restriction"):
            raise RestrictionDetected(str(data_["restriction"]), str(data_.get("error", "")))
        return str(data_.get("message_id") or "") if data_.get("ok") else ""

    def set_group_allowlist(self, channel, group_ids: list[str]) -> None:
        self._request(
            "PUT", f"/v1/sessions/{self._key(channel)}/groups/allowlist", {"group_ids": group_ids}
        )

    def send_group_text(
        self,
        channel,
        group_id,
        text,
        *,
        mention_uid="",
        mention_name="",
        quote_msg_id="",
        quote_cli_msg_id="",
        quote_from_id="",
        quote_text="",
        quote_ts_ms=0,
        mentions=None,
    ) -> AdapterSendResult:
        path = f"/v1/sessions/{self._key(channel)}/groups/send"
        payload = {"thread_id": group_id, "text": text}
        if mention_uid and mention_name:
            payload["mention_uid"] = mention_uid
            payload["mention_name"] = mention_name
        # @ thêm người khác ngay trong thân tin: sidecar tìm đúng chữ "@<tên>" đã viết sẵn
        # trong ``text`` và gắn mã người đó vào (tin chào nhắc người đưa trợ lý vào nhóm).
        extra = [
            {"uid": str(m.get("uid") or ""), "name": str(m.get("name") or "")}
            for m in (mentions or [])
            if m.get("uid") and m.get("name")
        ]
        if extra:
            payload["mentions"] = extra
        if quote_msg_id:
            payload["quote"] = {
                "msg_id": quote_msg_id,
                "cli_msg_id": quote_cli_msg_id or quote_msg_id,
                "from_id": quote_from_id,
                "text": quote_text[:500],
                "ts": quote_ts_ms,
            }
        status, data = self._request("POST", path, payload)
        if status == 409 and data.get("error") == "no_session":
            self._restore(channel)
            status, data = self._request("POST", path, payload)
        if data.get("restriction"):
            raise RestrictionDetected(str(data["restriction"]), str(data.get("error", "")))
        if status == 200 and data.get("ok"):
            return AdapterSendResult(
                ok=True,
                message_id=str(data.get("message_id", "")),
                cli_message_id=str(data.get("cli_message_id", "")),
            )
        return AdapterSendResult(ok=False, error=str(data.get("error") or f"HTTP {status}"))

    def list_groups(self, channel) -> list[dict]:
        path = f"/v1/sessions/{self._key(channel)}/groups/sync"
        status, data = self._request("POST", path)
        if status == 409 and data.get("error") == "no_session":
            self._restore(channel)
            status, data = self._request("POST", path)
        if status != 200 or not data.get("ok"):
            raise SidecarError(str(data.get("error") or f"HTTP {status}"))
        return [g for g in (data.get("groups") or []) if isinstance(g, dict)]


def get_adapter() -> PersonalSessionAdapter:
    """Mock backend (dev/test) always uses the fake; real backend uses the sidecar."""
    if settings.ZALO_CHANNEL_BACKEND == "mock":
        from .fake import FakePersonalAdapter

        return FakePersonalAdapter()
    return SidecarAdapter()
