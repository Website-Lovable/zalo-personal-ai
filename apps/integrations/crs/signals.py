"""Every phone number a contact types ends up in "Khách để lại số".

The reply pipeline records the lead first, with the need the model understood. This safety
net runs a little later and only records what the pipeline did not (AI off, a person took
over, model error, voice message transcribed, number typed without asking for advice).
"""

from __future__ import annotations

from django.conf import settings
from django.db import transaction
from django.dispatch import receiver

from apps.conversations.inbound import inbound_message_received
from apps.conversations.models import Message


@receiver(inbound_message_received, dispatch_uid="crs.capture_typed_phone")
def schedule_capture(sender, message, conversation, channel, **kwargs):
    from .services import find_phone
    from .tasks import capture_typed_phone_task

    # A voice message has no text yet: it is transcribed by the time the task runs.
    if message.message_type != Message.MessageType.AUDIO and not find_phone([message.content]):
        return
    delay = max(0, settings.LEAD_CAPTURE_DELAY_SECONDS)
    transaction.on_commit(
        lambda: capture_typed_phone_task.apply_async((message.pk,), countdown=delay)
    )
