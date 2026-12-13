"""Songs the assistant writes and, when a music service key is set, records and sends on Zalo.

The lyrics with chords always go out as the normal text reply. One ``Song`` row is kept only
when the model also asks for a recorded song: it is the audit trail of what was sent and the
counter behind the per-tenant / per-contact daily limits (``services.remaining_today``).
"""

from __future__ import annotations

from django.db import models

from common.models import TenantScopedModel


class Song(TenantScopedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Chờ gửi lời trước"
        SENT = "sent", "Đã gửi"
        FAILED = "failed", "Lỗi"
        BLOCKED = "blocked", "Bị chặn (nội dung cấm)"
        OVER_LIMIT = "over_limit", "Hết hạn mức ngày"
        DROPPED = "dropped", "Không gửi"

    conversation = models.ForeignKey(
        "conversations.Conversation", on_delete=models.CASCADE, related_name="songs"
    )
    reply_log = models.OneToOneField(
        "ai_engine.AIReplyLog",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="song",
    )
    title = models.CharField(max_length=120, blank=True)
    style = models.CharField(max_length=300, blank=True)  # English genre/mood/instruments
    # [{"name": "Verse 1", "lines": ["...", ...]}, ...] - what is sung, without chords.
    sections = models.JSONField(default=list, blank=True)
    lyrics = models.TextField(blank=True)  # the same, flattened, for search and admin
    seconds = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    provider = models.CharField(max_length=40, blank=True)  # elevenlabs | mock
    model = models.CharField(max_length=100, blank=True)
    error = models.CharField(max_length=300, blank=True)
    # Copy of the recorded mp3 for the dashboard library (V6.0). Empty when no recording was
    # made or it is larger than MUSIC_LIBRARY_MAX_BYTES.
    audio = models.BinaryField(null=True, blank=True, editable=False)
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
        return f"{self.title or 'Bài hát'} #{self.pk} ({self.status})"
