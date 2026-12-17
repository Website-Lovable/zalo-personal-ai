"""Nhóm Zalo (Phase: Trợ lý nhóm học viên). Isolated from the 1-1 pipeline on purpose, the
same way ``apps.channels.providers.personal_unofficial`` is isolated: a group's content is
never read or stored unless the owner has explicitly turned that group on here, and every
model carries ``tenant`` like the rest of the app (CLAUDE.md rule 1).
"""

from __future__ import annotations

from django.db import models

from common.models import TenantScopedModel


class GroupStatus(models.TextChoices):
    OFF = "off", "Chưa bật"
    ACTIVE = "active", "Đang chạy"
    PAUSED = "paused", "Tạm dừng"
    REMOVED = "removed", "Bị mời ra khỏi nhóm"


class ZaloGroup(TenantScopedModel):
    """One Zalo group the owner may let the assistant read and answer in.

    ``status`` starts at ``off``: the sidecar only forwards content for groups whose
    ``zalo_group_id`` is on the channel's pushed allowlist (``tasks.sync_group_allowlist``),
    so a group stays completely silent, unread and unstored until an owner/admin enables it.
    """

    channel = models.ForeignKey(
        "zalo_channels.Channel", on_delete=models.CASCADE, related_name="zalo_groups"
    )
    zalo_group_id = models.CharField(max_length=64)
    name = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=10, choices=GroupStatus.choices, default=GroupStatus.OFF)
    member_count = models.PositiveIntegerField(default=0)
    # Mẫu ngành / cách xưng hô (đào tạo, spa, bất động sản...); giữ tối giản cho bản 2 ngày.
    industry = models.CharField(max_length=30, default="training")
    assistant_name = models.CharField(max_length=100, blank=True)
    # Chức danh của chủ tài khoản khi trợ lý nhắc tới trong nhóm ("GĐKD Học Viện AI"), để câu
    # tự giới thiệu đúng như chủ chốt 16/12/2026. Trống = chỉ gọi tên chủ như cũ.
    owner_title = models.CharField(max_length=120, blank=True)
    # Cách gọi chủ tài khoản TRONG NHÓM ("Anh Sơn"), tách khỏi tên thật lưu ở hồ sơ chủ
    # ("Nguyễn Thế Sơn") vì kênh nhắn riêng 1-1 vẫn dùng tên thật. Trống = lấy tên ở hồ sơ chủ.
    owner_display = models.CharField(max_length=120, blank=True)
    # 0 = không giới hạn (mặc định, theo yêu cầu của chủ); đặt số > 0 để bật lại trần.
    max_replies_per_day = models.PositiveIntegerField(default=0)
    max_replies_per_hour = models.PositiveIntegerField(default=0)
    # Mặc định TẮT (CLAUDE.md rule 3: AI chỉ đề xuất). Chỉ owner mới được bật, giống xác nhận
    # rủi ro bằng văn bản ở rule 2 — bật rồi thì bản nháp đạt tốc độ cho phép sẽ tự gửi luôn,
    # không chờ duyệt từng tin.
    auto_send = models.BooleanField(default=False)
    enabled_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    enabled_at = models.DateTimeField(null=True, blank=True)
    #: Lần đã tự giới thiệu với nhóm (chỉ chào một lần, chào lại đọc như spam).
    introduced_at = models.DateTimeField(null=True, blank=True)
    #: Nhóm để thử, không phải nhóm khách thật. Quà gửi vào nhóm thử KHÔNG bị khóa, nên
    #: vẫn dùng lại được cho nhóm khách sau này (anh Sơn 17/12/2026).
    is_test = models.BooleanField(default=False)
    #: Ai đã thêm trợ lý vào nhóm này (sự kiện "join" của Zalo). Tin chào nhắc đúng người đó
    #: và @ họ thật (anh Sơn 16/12/2026: "nhắc đến việc anh đưa vào nhóm và giao nhiệm vụ").
    added_by_uid = models.CharField(max_length=64, blank=True)
    added_by_name = models.CharField(max_length=255, blank=True)
    removed_at = models.DateTimeField(null=True, blank=True)  # bị mời ra khỏi nhóm

    class Meta:
        ordering = ["-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["channel", "zalo_group_id"], name="unique_group_per_channel"
            )
        ]

    def __str__(self):
        return self.name or self.zalo_group_id

    @property
    def is_active(self) -> bool:
        return self.status == GroupStatus.ACTIVE


class GroupMessage(TenantScopedModel):
    """A copy of one message in an active group. Kept 90 days (Phase plan mục 8), then purged
    by a scheduled task — members did not consent individually to longer storage.
    """

    class Direction(models.TextChoices):
        INBOUND = "inbound", "Từ nhóm"
        OUTBOUND = "outbound", "Trợ lý gửi"

    group = models.ForeignKey(ZaloGroup, on_delete=models.CASCADE, related_name="messages")
    direction = models.CharField(max_length=10, choices=Direction.choices)
    zalo_msg_id = models.CharField(max_length=100, blank=True)
    #: Mã tin do máy gửi đặt (``cliMsgId``). Zalo gửi tin trích dẫn kèm mã này chứ không phải
    #: ``zalo_msg_id``, nên thiếu nó thì "reply dưới tin quà nào" không tra ra được món nào.
    zalo_cli_msg_id = models.CharField(max_length=100, blank=True)
    from_zalo_uid = models.CharField(max_length=64, blank=True)
    from_name = models.CharField(max_length=255, blank=True)
    text = models.TextField(blank=True)
    mentions_me = models.BooleanField(default=False)
    replies_to_me = models.BooleanField(default=False)
    quote_msg_id = models.CharField(max_length=100, blank=True)
    zalo_timestamp = models.DateTimeField(null=True, blank=True)
    idempotency_key = models.CharField(max_length=255, unique=True)

    class Meta:
        ordering = ["-zalo_timestamp", "-id"]
        indexes = [models.Index(fields=["group", "zalo_timestamp"])]


class GroupReplyDraft(TenantScopedModel):
    """An AI-written reply to an inbound group message, held for one tap before it goes out
    (CLAUDE.md rule 3: AI only proposes). Day-1 scope only drafts direct Q&A replies
    (mentioned / quoted); scheduled content posts are a separate, later model.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Chờ duyệt"
        APPROVED = "approved", "Đã duyệt"
        SENT = "sent", "Đã gửi"
        REJECTED = "rejected", "Từ chối"
        EXPIRED = "expired", "Hết hạn"

    group = models.ForeignKey(ZaloGroup, on_delete=models.CASCADE, related_name="drafts")
    trigger_message = models.ForeignKey(GroupMessage, on_delete=models.CASCADE, related_name="+")
    draft_text = models.TextField()
    mention_uid = models.CharField(max_length=64, blank=True)
    mention_name = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    handled_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    handled_at = models.DateTimeField(null=True, blank=True)
    # Why an auto-send did not go out and the draft is still waiting for a human.
    hold_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-id"]
