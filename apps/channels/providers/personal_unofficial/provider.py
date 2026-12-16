"""Provider for personal Zalo accounts. Every send goes through the guard in ``limits.py``.

Inbound events arrive from the sidecar (``webhook.py``) in the sidecar's own event format,
not in a Zalo format, so the core never depends on the login library.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from datetime import UTC, datetime
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..base import ChannelEvent, ChannelProvider, InboundMessage, SendResult
from .adapter import (
    AdapterSendResult,
    RestrictionDetected,
    SidecarError,
    SidecarStandby,
    get_adapter,
)
from .limits import check_send, stop_state

SIGNATURE_HEADER = "X-ZP-Signature"
TIMESTAMP_HEADER = "X-ZP-Timestamp"
# Two-machine mode: a send refused because this machine is on standby is retried this much
# later (by then the takeover is done and the job runs on the active machine's worker).
STANDBY_RETRY_SECONDS = 20


def sign(secret: str, timestamp: str, body: bytes) -> str:
    message = timestamp.encode() + b"." + body
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def verify_signature(headers, body: bytes, secret: str | None = None) -> bool:
    """HMAC-SHA256 over ``"<timestamp>.<body>"`` with the shared sidecar secret."""
    secret = secret if secret is not None else settings.ZALO_PERSONAL_SIDECAR_SECRET
    timestamp = headers.get(TIMESTAMP_HEADER, "")
    given = headers.get(SIGNATURE_HEADER, "")
    if not (secret and timestamp and given):
        return False
    try:
        age = abs(time.time() - int(timestamp))
    except ValueError:
        return False
    if age > settings.ZALO_PERSONAL_SIGNATURE_TOLERANCE_SECONDS:
        return False
    return hmac.compare_digest(sign(secret, timestamp, body), given)


# zca-js ``msgType`` -> Message.message_type ("link" is stored as text).
_MSG_TYPES = {
    "webchat": "text",
    "chat.photo": "image",
    "chat.gif": "image",
    "chat.doodle": "image",
    "chat.video.msg": "video",
    "chat.sticker": "sticker",
    "chat.voice": "audio",
    "share.file": "file",
    "chat.location.new": "location",
    "chat.link": "link",
    "chat.recommended": "link",
}


def _attachment(value) -> dict:
    """Keep only http(s) links and short strings from the sidecar's attachment."""
    if not isinstance(value, dict):
        return {}
    out = {}
    for key in ("href", "thumb"):
        link = str(value.get(key) or "")
        if link.lower().startswith(("https://", "http://")):
            out[key] = link[:2000]
    for key in ("title", "description"):
        text = str(value.get(key) or "").strip()
        if text:
            out[key] = text[:1000]
    return out


class PersonalUnofficialProvider(ChannelProvider):
    channel_type = "zalo_personal"

    def verify_webhook(self, headers, body: bytes) -> bool:
        return verify_signature(headers, body)

    def parse_webhook(self, payload: dict[str, Any]) -> list[InboundMessage]:
        return [e.message for e in self.parse_events(payload) if e.message is not None]

    def parse_events(self, payload: dict[str, Any]) -> list[ChannelEvent]:
        """Sidecar event ``{"type": "message"|"group_event", "event_id", "message"/...}``.

        ``is_self`` marks the owner's own messages typed on the phone, stored as outbound so
        the conversation copy stays complete. A group message only ever arrives for a group
        the sidecar has been told (via the allowlist) is bật; see ``_parse_group_message``.
        """
        if payload.get("type") == "group_event":
            return [
                ChannelEvent(
                    kind="group_removed",
                    event_name="group_event",
                    dedupe_key=(
                        f"group_event:{payload.get('thread_id', '')}:{timezone.now().timestamp()}"
                    ),
                    user_id=str(payload.get("thread_id") or ""),
                )
            ]
        if payload.get("type") != "message":
            return []
        msg = payload.get("message") or {}
        if msg.get("thread_type") == "group":
            return [self._parse_group_message(payload, msg)]
        msg_id = str(msg.get("msg_id") or payload.get("event_id") or "")
        thread_id = str(msg.get("thread_id") or "")
        if thread_id and thread_id == str((self.channel.config or {}).get("zalo_account_id")):
            return []  # the account's own notes thread (lead notices to the owner): not a chat
        text = msg.get("text")
        is_text = isinstance(text, str)
        sent_at = None
        if msg.get("ts"):
            try:
                sent_at = datetime.fromtimestamp(int(msg["ts"]) / 1000, tz=UTC)
            except (TypeError, ValueError):
                sent_at = None
        connected_at = getattr(self.channel, "connected_at", None)
        if msg.get("catchup") and sent_at and connected_at and sent_at < connected_at:
            # Fetched after a reconnect (15/12/2026 catch-up) but older than this channel's
            # Zalo login: history from before the assistant was connected, never answered.
            return []
        attachment = _attachment(msg.get("attachment"))
        message_type = "text" if is_text else _MSG_TYPES.get(str(msg.get("msg_type") or ""))
        if not is_text and message_type is None:
            message_type = "other"
        if is_text:
            body = text
        elif message_type == "link":
            message_type = "text"  # a shared link reads like text: title + address
            body = " ".join(x for x in (attachment.get("title"), attachment.get("href")) if x)
        else:
            body = attachment.get("title") or attachment.get("description") or ""  # caption
        inbound = InboundMessage(
            sender_id=thread_id,
            text=body,
            message_id=msg_id,
            sent_at=sent_at,
            sender_name="" if msg.get("is_self") else str(msg.get("from_name") or "")[:255],
            message_type=message_type,
            raw={},
            attachment=attachment,
            cli_message_id=str(msg.get("cli_msg_id") or "")[:100],
        )
        return [
            ChannelEvent(
                kind="message",
                event_name="message",
                dedupe_key=msg_id,
                user_id=thread_id,
                message=inbound,
                outbound=bool(msg.get("is_self")),
            )
        ]

    @staticmethod
    def _parse_group_message(payload: dict[str, Any], msg: dict[str, Any]) -> ChannelEvent:
        """A message from an allowlisted group. Never stored or acted on unless the group is
        ``active`` in Django (``apps.groups``); see ``apps.groups.inbound.handle_group_message``.
        """
        msg_id = str(msg.get("msg_id") or payload.get("event_id") or "")
        group_id = str(msg.get("thread_id") or "")
        text = msg.get("text")
        sent_at = None
        if msg.get("ts"):
            try:
                sent_at = datetime.fromtimestamp(int(msg["ts"]) / 1000, tz=UTC)
            except (TypeError, ValueError):
                sent_at = None
        quote = msg.get("quote") if isinstance(msg.get("quote"), dict) else None
        inbound = InboundMessage(
            sender_id=str(msg.get("from_id") or ""),
            text=text if isinstance(text, str) else "",
            message_id=msg_id,
            sent_at=sent_at,
            sender_name=str(msg.get("from_name") or "")[:255],
            message_type="text" if isinstance(text, str) else "other",
            raw={
                "group_id": group_id,
                "mentions_me": bool(msg.get("mentions_me")),
                "replies_to_me": bool(msg.get("replies_to_me")),
                "quote_msg_id": str(quote.get("msg_id") or "") if quote else "",
            },
            cli_message_id=str(msg.get("cli_msg_id") or "")[:100],
        )
        return ChannelEvent(
            kind="group_message",
            event_name="group_message",
            dedupe_key=f"group:{group_id}:{msg_id}" if msg_id else str(payload.get("event_id", "")),
            user_id=group_id,
            message=inbound,
            outbound=bool(msg.get("is_self")),
        )

    def send_text(self, recipient_id: str, text: str) -> SendResult:
        from apps.channels.models import Channel
        from apps.contacts.models import Contact
        from common import cluster

        from . import control

        if not cluster.is_leader():
            # Two-machine mode: only the active machine holds the Zalo session.
            return SendResult(
                ok=False, error="cluster:standby", retry_after_seconds=STANDBY_RETRY_SECONDS
            )
        with transaction.atomic():
            # Row lock: serializes sends of one channel so the caps cannot be overrun.
            channel = Channel.objects.select_for_update().get(pk=self.channel.pk)
            contact = Contact.objects.filter(
                tenant=channel.tenant, channel=channel, zalo_user_id=recipient_id
            ).first()
            decision = check_send(channel, contact)
            if not decision.allowed:
                return SendResult(
                    ok=False,
                    error=f"guard:{decision.reason}: {decision.message}",
                    retry_after_seconds=decision.retry_after_seconds,
                )
            try:
                result = get_adapter().send_text(channel, recipient_id, text)
            except RestrictionDetected as exc:
                restriction = exc
            except SidecarStandby:
                return SendResult(
                    ok=False, error="cluster:standby", retry_after_seconds=STANDBY_RETRY_SECONDS
                )
            except SidecarError as exc:
                restriction, result = None, AdapterSendResult(ok=False, error=str(exc))
            else:
                restriction = None
                if result.ok:
                    # Written under the lock: the next sender sees it before our Message row
                    # exists, so the minimum gap (and therefore the caps) hold across workers.
                    config = dict(channel.config or {})
                    config["last_sent_at"] = timezone.now().isoformat()
                    Channel.objects.filter(pk=channel.pk).update(config=config)
                    channel.config = self.channel.config = config
        if restriction is not None:
            control.handle_restriction(channel, restriction)
            return SendResult(ok=False, error=f"restricted:{restriction.kind}")
        if not result.ok:
            control.record_send_failure(channel, result.error)
            return SendResult(ok=False, error=result.error)
        control.record_send_success(channel)
        return SendResult(ok=True, message_id=result.message_id)

    def send_owner_notice(
        self, recipient_id: str, text: str, *, configured: bool = False
    ) -> SendResult:
        """A notice from the app to the tenant owner's OTHER Zalo account (e.g. a new lead).

        Zalo refuses a message to the sending account itself, so the notice goes from this
        account to another account of the same owner: one connected as a channel of the same
        tenant. Not a message to a third party, so the contact rules (messaged first, reply
        window) do not apply; the stop switches, the cluster leader and restriction handling do.
        """
        from apps.channels.models import Channel
        from apps.contacts.models import Contact
        from common import cluster

        from . import control

        if not cluster.is_leader():
            return SendResult(
                ok=False, error="cluster:standby", retry_after_seconds=STANDBY_RETRY_SECONDS
            )
        channel = Channel.objects.get(pk=self.channel.pk)
        stopped = stop_state(channel)
        if stopped is not None:
            return SendResult(ok=False, error=f"guard:{stopped.reason}: {stopped.message}")
        own_id = str((channel.config or {}).get("zalo_account_id") or "")
        owner_ids = {
            str((c.config or {}).get("zalo_account_id") or "")
            for c in Channel.objects.for_tenant(channel.tenant).filter(
                channel_type=channel.channel_type, deleted_at__isnull=True
            )
        }
        # Zalo gives one person a different user id per viewing account, so the owner's main
        # account usually appears here as a contact id. It counts when the owner configured it
        # (``configured``) and that account has chatted with this one at least once.
        owner_contact = (
            configured
            and Contact.objects.filter(
                tenant=channel.tenant,
                channel=channel,
                zalo_user_id=recipient_id,
                has_messaged_first=True,
            ).exists()
        )
        if not recipient_id or recipient_id == own_id:
            return SendResult(ok=False, error="not_owner_account")
        if recipient_id not in owner_ids and not owner_contact:
            return SendResult(ok=False, error="not_owner_account")
        try:
            result = get_adapter().send_text(channel, recipient_id, text)
        except RestrictionDetected as exc:
            control.handle_restriction(channel, exc)
            return SendResult(ok=False, error=f"restricted:{exc.kind}")
        except (SidecarStandby, SidecarError) as exc:
            return SendResult(ok=False, error=str(exc)[:200])
        if not result.ok:
            return SendResult(ok=False, error=result.error)
        return SendResult(ok=True, message_id=result.message_id)
