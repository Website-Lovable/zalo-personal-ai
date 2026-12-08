"""Image design flow: model request -> checks -> picture -> card -> sent on Zalo after the text.

1. ``parse_request`` reads the ``image`` block of the reply JSON.
2. ``record_request`` (pipeline, auto-reply runs only) stores it as a ``DesignImage``: pending,
   blocked (forbidden content) or over_limit (daily caps). Drafts that need a person never
   get a picture: the owner sends their own.
3. ``after_text_sent`` (pipeline, right after the reply text went out) queues ``make_and_send``
   on Celery, so a slow picture service never delays the text.
"""

from __future__ import annotations

import json
import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from common.audit import log_action

from .compose import SIZES, compose
from .generator import GeneratorError, TemplateGenerator, get_generator
from .models import DesignImage
from .rules import AVAILABLE, UNAVAILABLE, blocked_reason

logger = logging.getLogger(__name__)
KINDS = {k.value for k in DesignImage.Kind}
COUNTED = (DesignImage.Status.PENDING, DesignImage.Status.SENT)


def parse_request(llm_text: str) -> dict:
    """{"use_photo", "kind", "scene", "title", "text"} from the model's JSON, or {}.

    ``use_photo`` is turned into ``photo_urls`` by the pipeline, which knows the photos."""
    try:
        data = json.loads(llm_text)
    except (TypeError, ValueError):
        return {}
    block = data.get("image") if isinstance(data, dict) else None
    if not isinstance(block, dict):
        return {}
    kind = str(block.get("kind") or "").strip().lower()
    if kind not in KINDS:
        return {}
    text = str(block.get("text") or "").strip()
    poem = data.get("poem")
    lines = poem.get("lines") if isinstance(poem, dict) else None
    if kind == "poem" and isinstance(lines, list) and any(str(x).strip() for x in lines):
        # The poem of the text reply (field 'poem', checked by apps/ai_engine/poetry.py when
        # present) wins, so the poster and the message carry the same verses.
        text = "\n".join(str(x).strip() for x in lines)
    return {
        "use_photo": block.get("use_photo") is True,
        "kind": kind,
        "scene": " ".join(str(block.get("scene") or "").split())[:600],
        "title": " ".join(str(block.get("title") or "").split())[:120],
        "text": text[:900],
    }


def enabled_for(conversation) -> bool:
    from apps.ai_engine import skills

    return (
        bool(settings.AI_IMAGE_ENABLED)
        and conversation.channel.is_personal
        and skills.allowed(conversation.tenant_id, skills.DESIGN)
    )


def remaining_today(conversation, now=None) -> int:
    """Images still allowed today for this conversation: min(tenant left, contact left)."""
    local = timezone.localtime(now or timezone.now())
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    today = DesignImage.objects.for_tenant(conversation.tenant).filter(
        created_at__gte=start, created_at__lt=start + timedelta(days=1), status__in=COUNTED
    )
    tenant_left = settings.AI_IMAGE_DAILY_LIMIT_PER_TENANT - today.count()
    contact_left = (
        settings.AI_IMAGE_DAILY_LIMIT_PER_CONTACT
        - today.filter(conversation__contact=conversation.contact).count()
    )
    return max(0, min(tenant_left, contact_left))


def availability_note(conversation, now=None) -> str:
    """Line for the volatile prompt; "" on channels that cannot send images at all."""
    if not enabled_for(conversation):
        return ""
    return AVAILABLE if remaining_today(conversation, now) > 0 else UNAVAILABLE


def record_request(run, conversation, request: dict) -> DesignImage | None:
    if not request or not enabled_for(conversation):
        return None
    request = {k: v for k, v in request.items() if k != "use_photo"}
    request["photo_urls"] = [
        [str(u)[:2000] for u in (links if isinstance(links, list) else [links]) if u][:2]
        for links in (request.get("photo_urls") or [])[:4]
    ]
    status, error = DesignImage.Status.PENDING, ""
    reason = blocked_reason(request["scene"]) or blocked_reason(
        request["title"], request["text"], allow_people=bool(request["photo_urls"])
    )
    if reason:
        status, error = DesignImage.Status.BLOCKED, f"blocked:{reason}"
    elif remaining_today(conversation) <= 0:
        status, error = DesignImage.Status.OVER_LIMIT, "daily limit"
    design = DesignImage.objects.create(
        tenant=conversation.tenant,
        conversation=conversation,
        reply_log=run,
        status=status,
        error=error,
        data_origin=conversation.data_origin,
        **request,
    )
    if status != DesignImage.Status.PENDING:
        log_action("design.image_refused", obj=design, changes={"status": status, "error": error})
    else:
        from apps.ai_engine import skills

        skills.record_use(conversation.tenant_id, skills.DESIGN)
    return design


def after_text_sent(run) -> bool:
    """Queue the picture of ``run`` (if any) now that its text was sent."""
    design = DesignImage.objects.filter(reply_log=run, status=DesignImage.Status.PENDING).first()
    if design is None:
        return False
    from .tasks import make_and_send_image

    transaction.on_commit(lambda: make_and_send_image.delay(design.pk))
    return True


def render(design: DesignImage) -> tuple[bytes, str, str, int, int]:
    """(jpeg, provider, model, width, height). Falls back to the free template on errors."""
    width, height = SIZES[design.kind]
    generator = get_generator()
    try:
        picture = generator.generate(design.scene, width, height)
    except GeneratorError as exc:
        logger.warning("image service failed for design %s: %s", design.pk, exc)
        design.error = str(exc)[:300]
        picture = TemplateGenerator().generate(design.scene, width, height)
    photos = load_photos(design)
    jpeg = compose(
        picture.image,
        design.kind,
        design.title,
        design.text,
        photos=photos,
        scene=design.scene,
        painted=picture.provider == TemplateGenerator.name,
        seed=design.pk or 0,
    )
    return jpeg, picture.provider, picture.model, width, height


def load_photos(design: DesignImage) -> list:
    """The contact's own photos for ``design`` as PIL images (upright), [] when none load.

    Only Zalo's media hosts are fetched (``media.fetch_image``). A photo that cannot be
    loaded is left out; with none the poster is still sent, without a photo.
    """
    if not design.photo_urls:
        return []
    import base64
    import io

    from PIL import Image, ImageOps

    from apps.ai_engine import media

    photos = []
    for links in design.photo_urls[:4]:
        loaded = None
        for url in links if isinstance(links, list) else [links]:
            loaded = loaded or media.fetch_image(url)
        if loaded is None:
            continue
        try:
            image = Image.open(io.BytesIO(base64.b64decode(loaded.data)))
            image = ImageOps.exif_transpose(image).convert("RGB")
        except Exception as exc:  # noqa: BLE001 - a broken photo only drops that photo
            logger.info("design %s: unreadable photo (%s)", design.pk, exc.__class__.__name__)
            continue
        photos.append(image)
    if not photos:
        design.error = (design.error + " photo_unavailable").strip()[:300]
    return photos


def make_and_send(design_id: int) -> DesignImage | None:
    """Draw the picture and send it to the contact (Celery). Never raises."""
    from apps.conversations.models import Message
    from apps.permissions import checker

    design = (
        DesignImage.objects.select_related(
            "tenant", "conversation__channel", "conversation__contact"
        )
        .filter(pk=design_id, status=DesignImage.Status.PENDING)
        .first()
    )
    if design is None:
        return None
    conversation = design.conversation
    late = checker.skip_reason(conversation)  # emergency stop / takeover meanwhile
    if late:
        return _done(design, DesignImage.Status.DROPPED, f"late:{late}")
    try:  # the personal Zalo package is optional and isolated (CLAUDE.md rule 2)
        from apps.channels.providers.personal_unofficial import control
        from apps.channels.providers.personal_unofficial.adapter import (
            RestrictionDetected,
            get_adapter,
        )
    except ImportError:  # pragma: no cover - Phase 2b not installed
        return _done(design, DesignImage.Status.FAILED, "no personal adapter")
    adapter = get_adapter()
    try:
        jpeg, provider, model, width, height = render(design)
    except Exception as exc:  # noqa: BLE001 - a broken picture must not break anything else
        logger.exception("design %s could not be drawn", design.pk)
        return _done(design, DesignImage.Status.FAILED, f"render:{exc.__class__.__name__}")
    design.provider, design.model = provider, model
    if len(jpeg) <= settings.DESIGN_LIBRARY_MAX_BYTES:
        design.image = jpeg  # kept for the dashboard library
    try:
        message_id = adapter.send_image(
            conversation.channel, conversation.contact.zalo_user_id, jpeg, width, height
        )
    except RestrictionDetected as exc:  # same safety stop as a text send (CLAUDE.md rule 2)
        control.handle_restriction(conversation.channel, exc)
        return _done(design, DesignImage.Status.FAILED, f"restriction:{exc.kind}")
    except Exception as exc:  # noqa: BLE001 - a picture never breaks the conversation
        logger.warning("design %s send failed: %s", design.pk, exc.__class__.__name__)
        message_id = ""
    if not message_id:
        return _done(design, DesignImage.Status.FAILED, design.error or "send failed")
    message, _ = Message.objects.get_or_create(
        idempotency_key=f"zalo:{conversation.channel_id}:outbound:{message_id}"[:255],
        defaults={
            "tenant": conversation.tenant,
            "conversation": conversation,
            "direction": Message.Direction.OUTBOUND,
            "content": f"[Ảnh AI thiết kế] {design.title or design.get_kind_display()}",
            "message_type": Message.MessageType.IMAGE,
            "is_ai_generated": True,
            "zalo_message_id": message_id[:100],
            "zalo_timestamp": timezone.now(),
            "data_origin": conversation.data_origin,
        },
    )
    design.output_message = message
    return _done(design, DesignImage.Status.SENT, design.error)


def _done(design: DesignImage, status: str, error: str = "") -> DesignImage:
    design.status, design.error = status, (error or "")[:300]
    design.save()
    log_action(
        f"design.image_{status}",
        obj=design,
        changes={"kind": design.kind, "provider": design.provider, "error": design.error},
    )
    return design
