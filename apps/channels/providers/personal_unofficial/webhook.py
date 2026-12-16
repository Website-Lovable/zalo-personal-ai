"""Events pushed by the sidecar: ``POST /webhooks/zalo-personal/<channel webhook_key>/``.

Event types (all signed with the shared sidecar secret, see ``provider.verify_signature``):
- ``message``: a 1-1 message (inbound, or the owner's own when ``is_self``) -> inbox.
- ``restriction``: a restriction sign (``kind``, ``detail``) -> the channel stops itself.
  ``kind == "disconnected"`` (dropped connection) reconnects instead, see
  ``control.handle_disconnect``.
- ``session_updated``: refreshed session cookies -> stored encrypted.
- ``group_event``: the assistant was removed from an allowlisted group -> that group stops
  (``apps.groups.inbound.handle_group_removed``); the channel itself is unaffected.
"""

from __future__ import annotations

import json

from django.conf import settings
from django.http import Http404, JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from apps.channels.models import Channel, ChannelType

from . import control
from .provider import verify_signature

MAX_BODY_BYTES = 256 * 1024


@method_decorator(csrf_exempt, name="dispatch")
class PersonalSidecarWebhookView(View):
    def post(self, request, key):
        if not settings.ZALO_PERSONAL_UNOFFICIAL_ENABLED:
            raise Http404
        if len(request.body) > MAX_BODY_BYTES:
            return JsonResponse({"status": "rejected", "reason": "too large"}, status=400)
        if not verify_signature(request.headers, request.body):
            return JsonResponse({"status": "rejected", "reason": "bad signature"}, status=401)
        channel = Channel.objects.filter(
            webhook_key=key, channel_type=ChannelType.ZALO_PERSONAL, is_active=True
        ).first()
        if channel is None:
            raise Http404
        try:
            payload = json.loads(request.body)
        except ValueError:
            return JsonResponse({"status": "rejected", "reason": "invalid body"}, status=400)
        if not isinstance(payload, dict):
            return JsonResponse({"status": "rejected", "reason": "invalid body"}, status=400)

        kind = payload.get("type")
        known = (channel.config or {}).get("zalo_account_id")
        account_id = str(payload.get("account_id") or "")
        if known and account_id and account_id != known and kind != "restriction":
            control.auto_stop(channel, "account_changed", "event from another Zalo account")
            return JsonResponse({"status": "stopped"})
        if kind == "restriction":
            restriction = payload.get("restriction") or {}
            if restriction.get("kind") == "disconnected":
                # A dropped connection (e.g. listener close 1006) is not a restriction sign:
                # reconnect from the stored session; repeated drops still stop the channel.
                detail = str(restriction.get("detail") or "")[:500]
                if control.handle_disconnect(channel, detail):
                    return JsonResponse({"status": "reconnecting"})
                return JsonResponse({"status": "stopped"})
            control.auto_stop(
                channel,
                str(restriction.get("kind") or "warning")[:50],
                str(restriction.get("detail") or "")[:500],
            )
            return JsonResponse({"status": "stopped"})
        if kind == "session_updated":
            control.handle_session_update(
                channel, account_id=account_id, session=str(payload.get("session") or "")
            )
            return JsonResponse({"status": "ok"})
        if kind == "friend_event" and payload.get("event") == "friend_request":
            # Khách tự kết bạn để nhận quà: chương trình quà quyết có đồng ý hay không.
            from apps.gifts.tasks import handle_friend_request

            handle_friend_request.delay(channel.pk, str(payload.get("thread_id") or ""))
            return JsonResponse({"status": "ok"})
        if kind == "group_event" and payload.get("event") == "added_to_group":
            # Trợ lý vừa được ai đó thêm vào một nhóm: nhớ nhóm và nhớ ĐÚNG người đã thêm, để
            # tin chào nhắc tên họ. Nhóm vẫn mặc định TẮT cho tới khi chủ bật.
            from apps.groups.tasks import remember_group_added

            remember_group_added.delay(
                channel.pk,
                str(payload.get("thread_id") or ""),
                str(payload.get("group_name") or ""),
                str(payload.get("actor_id") or ""),
                str(payload.get("actor_name") or ""),
            )
            return JsonResponse({"status": "ok"})
        if kind in ("message", "group_event"):
            from apps.channels.services import record_webhook_event

            event = record_webhook_event(channel, payload, source="sidecar")
            return JsonResponse({"status": "ok" if event else "duplicate"})
        return JsonResponse({"status": "ignored"})
