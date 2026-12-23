from django.db import models
from django.db.models import Q
from django.utils import timezone

from common.models import TenantScopedModel


def takeover_active_q(now=None):
    """Conversations a person is handling right now: flag set and not yet expired (an expired
    takeover keeps ``human_takeover=True`` until released, so the flag alone over-counts)."""
    now = now or timezone.now()
    return Q(human_takeover=True) & (Q(takeover_until__isnull=True) | Q(takeover_until__gt=now))


class Conversation(TenantScopedModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Đang hoạt động"
        PAUSED = "paused", "Tạm dừng"
        ARCHIVED = "archived", "Lưu trữ"

    channel = models.ForeignKey(
        "zalo_channels.Channel", on_delete=models.CASCADE, related_name="conversations"
    )
    contact = models.ForeignKey(
        "contacts.Contact", on_delete=models.CASCADE, related_name="conversations"
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    last_message_at = models.DateTimeField(null=True, blank=True)
    ai_enabled = models.BooleanField(default=True)
    # Human takeover (Blueprint C6 #8): owner handles the thread, AI stays silent.
    human_takeover = models.BooleanField(default=False)
    takeover_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    takeover_at = models.DateTimeField(null=True, blank=True)
    # null = until released by hand; otherwise the AI may answer again after this time.
    takeover_until = models.DateTimeField(null=True, blank=True)
    # Lead nóng (Quy chế Zalo AI v3 #6): từ khoá gấp/cần ngay/muốn đặt trong tin khách gửi.
    is_hot_lead = models.BooleanField(default=False)
    hot_lead_keyword = models.CharField(max_length=50, blank=True)
    hot_lead_at = models.DateTimeField(null=True, blank=True)
    # Nhân viên phụ trách hội thoại này (Đợt 1).
    assigned_to = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assigned_conversations",
    )

    class Meta:
        ordering = ["-last_message_at", "-id"]

    def __str__(self):
        return f"Conversation #{self.pk} with {self.contact}"

    def takeover_active(self, now=None) -> bool:
        if not self.human_takeover:
            return False
        if self.takeover_until is None:
            return True
        return self.takeover_until > (now or timezone.now())


class Message(TenantScopedModel):
    class Direction(models.TextChoices):
        INBOUND = "inbound", "Nhận"
        OUTBOUND = "outbound", "Gửi"

    class MessageType(models.TextChoices):
        TEXT = "text", "Văn bản"
        IMAGE = "image", "Ảnh"
        FILE = "file", "Tệp"
        STICKER = "sticker", "Sticker"
        LOCATION = "location", "Vị trí"
        AUDIO = "audio", "Âm thanh"
        VIDEO = "video", "Video"
        OTHER = "other", "Khác"

    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="messages"
    )
    direction = models.CharField(max_length=10, choices=Direction.choices)
    content = models.TextField()
    message_type = models.CharField(
        max_length=10, choices=MessageType.choices, default=MessageType.TEXT
    )
    # Photo/video/file links from the channel: {"href", "thumb", "title", "description"}.
    attachment = models.JSONField(default=dict, blank=True)
    is_ai_generated = models.BooleanField(default=False)
    ai_confidence = models.FloatField(null=True, blank=True)
    was_approved = models.BooleanField(null=True, blank=True)  # null = auto
    approved_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    zalo_message_id = models.CharField(max_length=100, blank=True)
    zalo_cli_message_id = models.CharField(max_length=100, blank=True)
    zalo_timestamp = models.DateTimeField(null=True, blank=True)
    idempotency_key = models.CharField(max_length=255, unique=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["conversation", "zalo_message_id"],
                condition=~Q(zalo_message_id=""),
                name="uniq_zalo_message_per_conversation",
            ),
        ]


class PendingOwnerSend(TenantScopedModel):
    """'Chờ chủ gửi' inbox: drafts for channels in assist mode. The owner sends them by hand."""

    class Status(models.TextChoices):
        PENDING = "pending", "Chờ chủ gửi"
        SENT_BY_OWNER = "sent_by_owner", "Chủ đã gửi"
        DISMISSED = "dismissed", "Bỏ qua"

    channel = models.ForeignKey(
        "zalo_channels.Channel", on_delete=models.CASCADE, related_name="pending_owner_sends"
    )
    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="pending_owner_sends"
    )
    reply_to = models.ForeignKey(
        Message, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    draft_text = models.TextField()
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    handled_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    handled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class ConversationNote(TenantScopedModel):
    """Internal note on a conversation, seen only by the tenant's staff (never sent, never
    shown to the AI)."""

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="notes")
    author = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    body = models.TextField(max_length=2000)

    class Meta:
        ordering = ["-created_at", "-id"]
