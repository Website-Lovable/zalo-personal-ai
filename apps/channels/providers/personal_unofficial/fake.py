"""In-memory adapter for tests and local development. Never talks to Zalo.

Login: ``start_login`` returns a dummy QR; the first ``login_status`` poll says ``scanned``,
the second ``confirmed`` (tests can call ``confirm`` / ``expire`` directly).
Sending: every send is recorded in ``sent``; ``fail_next(...)`` scripts failures.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from django.utils import timezone

from .adapter import (
    AdapterSendResult,
    LoginChallenge,
    LoginState,
    LoginStatus,
    PersonalSessionAdapter,
    RestrictionDetected,
    SidecarError,
)

_PIXEL = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
    "YPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


class FakePersonalAdapter(PersonalSessionAdapter):
    name = "fake"

    #: login_id -> {"polls": int, "state": str, "account_id": str}
    logins: dict[str, dict] = {}
    #: (channel_id, thread_id, text)
    sent: list[tuple[int, str, str]] = []
    #: (channel_id, thread_id, msg_id, cli_msg_id, icon)
    reactions: list[tuple] = []
    #: (channel_id, thread_id, keyword)
    stickers: list[tuple] = []
    #: (channel_id, user_id) mỗi lần đồng ý kết bạn
    friends_accepted: list[tuple] = []
    #: (channel_id, thread_id, jpeg bytes, width, height)
    images: list[tuple] = []
    #: (channel_id, thread_id, file bytes, filename)
    files: list[tuple] = []
    #: scripted outcomes for the next sends: "error" or a RestrictionDetected kind
    _script: list[str] = []
    #: channel_id -> last allowlist pushed by apps.groups.services.sync_allowlist
    group_allowlists: dict[int, list[str]] = {}
    #: (channel_id, group_id, text actually sent, with the @mention prefix if any)
    group_sent: list[tuple] = []
    group_mentions: list = []
    group_quotes: list[dict] = []
    #: scripted outcomes for the next group sends: "error" or a RestrictionDetected kind
    _group_script: list[str] = []
    #: channel_id -> groups ``list_groups`` returns next, e.g. [{"group_id":.., "name":..,
    #: "member_count":..}]
    group_sync_results: dict[int, list[dict]] = {}
    #: scripted error messages for the next ``list_groups`` calls
    _sync_script: list[str] = []
    #: scripted restrictions for the next ``list_groups`` calls: a RestrictionDetected kind
    _sync_restriction_script: list[str] = []
    #: channel ids with a live session; ``drop_sessions`` simulates a sidecar restart
    live: set[int] = set()
    #: scripted outcomes for the next restores: a RestrictionDetected kind
    _restore_script: list[str] = []
    restores: int = 0
    account_id: str = "fake-zalo-account-1"
    display_name: str = "Chủ tài khoản (giả lập)"

    def start_login(self, channel) -> LoginChallenge:
        login_id = uuid.uuid4().hex
        FakePersonalAdapter.logins[login_id] = {
            "polls": 0,
            "state": LoginState.PENDING,
            "account_id": FakePersonalAdapter.account_id,
        }
        return LoginChallenge(
            login_id=login_id, qr_image=_PIXEL, expires_at=timezone.now() + timedelta(minutes=2)
        )

    def login_status(self, channel, login_id: str) -> LoginStatus:
        entry = FakePersonalAdapter.logins.get(login_id)
        if entry is None:
            return LoginStatus(state=LoginState.FAILED, error="unknown login")
        if entry["state"] not in LoginState.FINAL:
            entry["polls"] += 1
            entry["state"] = LoginState.SCANNED if entry["polls"] == 1 else LoginState.CONFIRMED
        if entry["state"] == LoginState.CONFIRMED:
            return LoginStatus(
                state=LoginState.CONFIRMED,
                account_id=entry["account_id"],
                display_name=FakePersonalAdapter.display_name,
                session=f"fake-session-{login_id}",
            )
        return LoginStatus(state=entry["state"])

    def react(self, channel, thread_id, msg_id, cli_msg_id, icon) -> bool:
        FakePersonalAdapter.reactions.append((channel.pk, thread_id, msg_id, cli_msg_id, icon))
        return True

    def send_sticker(self, channel, thread_id, keyword) -> str:
        FakePersonalAdapter.stickers.append((channel.pk, thread_id, keyword))
        return f"fake-sticker-{uuid.uuid4().hex[:8]}"

    def send_image(self, channel, thread_id, jpeg, width, height) -> str:
        FakePersonalAdapter.images.append((channel.pk, thread_id, jpeg, width, height))
        return f"fake-image-{uuid.uuid4().hex[:8]}"

    def send_file(self, channel, thread_id, data, filename) -> str:
        if FakePersonalAdapter._script:
            # Một Zalo chặn tin người lạ thì từ chối cả file lẫn chữ.
            outcome = FakePersonalAdapter._script[0]
            if outcome == "error":
                return ""
            FakePersonalAdapter._script.pop(0)
            raise RestrictionDetected(outcome, "fake restriction")
        FakePersonalAdapter.files.append((channel.pk, thread_id, data, filename))
        return f"fake-file-{uuid.uuid4().hex[:8]}"

    def send_text(self, channel, thread_id: str, text: str) -> AdapterSendResult:
        if FakePersonalAdapter._script:
            outcome = FakePersonalAdapter._script.pop(0)
            if outcome == "error":
                return AdapterSendResult(ok=False, error="fake send error")
            raise RestrictionDetected(outcome, "fake restriction")
        FakePersonalAdapter.sent.append((channel.pk, thread_id, text))
        return AdapterSendResult(ok=True, message_id=f"fake-{uuid.uuid4().hex[:12]}")

    def set_group_allowlist(self, channel, group_ids) -> None:
        FakePersonalAdapter.group_allowlists[channel.pk] = list(group_ids)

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
        if FakePersonalAdapter._group_script:
            outcome = FakePersonalAdapter._group_script.pop(0)
            if outcome == "error":
                return AdapterSendResult(ok=False, error="fake group send error")
            raise RestrictionDetected(outcome, "fake restriction")
        sent_text = f"@{mention_name} {text}" if mention_uid and mention_name else text
        FakePersonalAdapter.group_mentions.append(list(mentions or []))
        FakePersonalAdapter.group_sent.append((channel.pk, group_id, sent_text))
        if quote_msg_id:
            FakePersonalAdapter.group_quotes.append(
                {
                    "msg_id": quote_msg_id,
                    "cli_msg_id": quote_cli_msg_id or quote_msg_id,
                    "from_id": quote_from_id,
                    "text": quote_text,
                    "ts_ms": quote_ts_ms,
                }
            )
        token = uuid.uuid4().hex[:12]
        return AdapterSendResult(
            ok=True, message_id=f"fake-group-{token}", cli_message_id=f"fake-cli-{token}"
        )

    def list_groups(self, channel) -> list[dict]:
        if FakePersonalAdapter._sync_restriction_script:
            raise RestrictionDetected(
                FakePersonalAdapter._sync_restriction_script.pop(0), "fake sync restriction"
            )
        if FakePersonalAdapter._sync_script:
            raise SidecarError(FakePersonalAdapter._sync_script.pop(0))
        return list(FakePersonalAdapter.group_sync_results.get(channel.pk, []))

    def logout(self, channel) -> None:
        FakePersonalAdapter.live.discard(channel.pk)

    def session_live(self, channel) -> bool:
        return channel.pk in FakePersonalAdapter.live

    def ensure_session(self, channel) -> str:
        if channel.pk in FakePersonalAdapter.live:
            return "live"
        FakePersonalAdapter.restores += 1
        if FakePersonalAdapter._restore_script:
            raise RestrictionDetected(FakePersonalAdapter._restore_script.pop(0), "fake restore")
        FakePersonalAdapter.live.add(channel.pk)
        return "restored"

    # --- test helpers ------------------------------------------------------------------

    @classmethod
    def expire(cls, login_id: str):
        cls.logins[login_id]["state"] = LoginState.EXPIRED

    @classmethod
    def fail_next(cls, *outcomes: str):
        cls._script.extend(outcomes)

    @classmethod
    def fail_next_restore(cls, *kinds: str):
        cls._restore_script.extend(kinds)

    @classmethod
    def fail_next_group_send(cls, *outcomes: str):
        cls._group_script.extend(outcomes)

    @classmethod
    def fail_next_sync(cls, *messages: str):
        cls._sync_script.extend(messages)

    @classmethod
    def restrict_next_sync(cls, *kinds: str):
        """Zalo từ chối đọc danh sách nhóm (phiên hết hiệu lực, tài khoản bị chặn...)."""
        cls._sync_restriction_script.extend(kinds)

    def accept_friend(self, channel, user_id: str) -> bool:
        self.friends_accepted.append((channel.pk, str(user_id)))
        return True

    @classmethod
    def reset(cls):
        cls.live.clear()
        cls._restore_script.clear()
        cls.restores = 0
        cls.logins.clear()
        cls.sent.clear()
        cls.reactions.clear()
        cls.stickers.clear()
        cls.friends_accepted.clear()
        cls.images.clear()
        cls.files.clear()
        cls._script.clear()
        cls.group_allowlists.clear()
        cls.group_sent.clear()
        cls.group_mentions.clear()
        cls.group_quotes.clear()
        cls._group_script.clear()
        cls.group_sync_results.clear()
        cls._sync_script.clear()
        cls._sync_restriction_script.clear()
        cls.account_id = "fake-zalo-account-1"
