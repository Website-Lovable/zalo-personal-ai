"""Images the assistant designs and sends on Zalo (cards, poem pictures, illustrations).

One row per image the model asked for. It is the audit trail of what was drawn and sent, and
the counter behind the per-tenant / per-contact daily limits (``services.quota``).
"""

from __future__ import annotations

from django.db import models

from common.models import TenantScopedModel


class DesignImage(TenantScopedModel):
    class Kind(models.TextChoices):
        CARD = "card", "Thiệp"
        POEM = "poem", "Ảnh kèm thơ"
        ILLUSTRATION = "illustration", "Ảnh minh hoạ"
        BANNER = "banner", "Banner"

    class Status(models.TextChoices):
        PENDING = "pending", "Chờ gửi chữ trước"
        SENT = "sent", "Đã gửi"
        FAILED = "failed", "Lỗi"
        BLOCKED = "blocked", "Bị chặn (nội dung cấm)"
        OVER_LIMIT = "over_limit", "Hết hạn mức ngày"
        DROPPED = "dropped", "Không gửi (tin chữ không tự gửi)"

    conversation = models.ForeignKey(
        "conversations.Conversation", on_delete=models.CASCADE, related_name="design_images"
    )
    reply_log = models.OneToOneField(
        "ai_engine.AIReplyLog",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="design_image",
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    scene = models.TextField(blank=True)  # English description for the picture generator
    title = models.CharField(max_length=120, blank=True)
    text = models.TextField(blank=True)  # Vietnamese text drawn on the image
    # The contact's own photos placed, unchanged, into the design: one [full, thumbnail]
    # pair of Zalo CDN links per photo, in the order sent.
    photo_urls = models.JSONField(default=list, blank=True)
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    provider = models.CharField(max_length=40, blank=True)  # cloudflare | template
    model = models.CharField(max_length=100, blank=True)
    error = models.CharField(max_length=300, blank=True)
    # Copy of the drawn JPEG for the dashboard library (V6.0). Empty for images made before
    # the library existed or larger than DESIGN_LIBRARY_MAX_BYTES.
    image = models.BinaryField(null=True, blank=True, editable=False)
    output_message = models.ForeignKey(
        "conversations.Message",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["tenant", "created_at"])]

    def __str__(self):
        return f"{self.get_kind_display()} #{self.pk} ({self.status})"
