"""Kho quà: the gifts the assistant hands out in Zalo groups.

One row = one gift in a tenant's own library (CLAUDE.md rule 1: the store is per tenant, never
shared, so a tenant renting the software loads its own gifts from its own spreadsheet).

The owner keeps the master list in Google Sheets; ``manage.py import_gifts`` copies it in and
keeps ``code`` as the key, so re-running the import updates rows instead of duplicating them.
"""

from __future__ import annotations

from django.db import models

from common.models import TenantScopedModel


class GiftItem(TenantScopedModel):
    #: Mã quà in the owner's sheet, e.g. "#S-002". Unique inside a tenant.
    code = models.CharField(max_length=32)
    title = models.CharField(max_length=300)
    #: Bộ phận the gift is written for ("Kinh doanh", "Kế toán"...). Free text: the sheet's
    #: "Nhóm khách" column is prose, and a fixed list would drop what the owner wrote.
    department = models.CharField(max_length=120, blank=True)
    topic = models.CharField(max_length=300, blank=True)
    gift_type = models.CharField(max_length=60, blank=True)
    #: Link to the gift itself (column "Link file"). Empty = cannot be handed out yet.
    file_url = models.URLField(max_length=500, blank=True)
    #: Bản sao chính file quà (.html) nằm trong ứng dụng, để GỬI KÈM FILE chứ không chỉ gửi
    #: link (anh Sơn 16/12/2026: link lạ làm khách sợ lừa đảo). Nạp bằng
    #: ``manage.py import_gift_files``, hoặc tự tải một lần từ Drive rồi lưu lại.
    file = models.FileField(upload_to="gifts/", blank=True, max_length=255)
    #: Only approved gifts may be posted; the sheet marks them "ĐÃ DUYỆT" or "BỎ".
    approved = models.BooleanField(default=False)
    approval_note = models.CharField(max_length=200, blank=True)
    #: Turned off by hand without deleting history (a gift that went out of date).
    is_active = models.BooleanField(default=True)
    #: Drive: file .html của quà và thư mục ngày nó được sản xuất ("Thứ 5_Ngày 17.12").
    source_file_id = models.CharField(max_length=120, blank=True)
    source_folder = models.CharField(max_length=160, blank=True)
    #: Ngày thư mục nguồn (để biết quà mới hay cũ khi chọn).
    produced_on = models.DateField(null=True, blank=True)
    #: How many times the gift has been posted. >0 nghĩa là KHÓA: anh Sơn 16/12/2026 yêu cầu
    #: "1 món quà không được gửi đi gửi lại 2 lần, bởi sẽ gây phản cảm khách hàng".
    posted_count = models.PositiveIntegerField(default=0)
    last_posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "code"], name="unique_gift_code_per_tenant")
        ]

    def __str__(self):
        return f"{self.code} {self.title}"[:80]

    @property
    def is_ready(self) -> bool:
        """Can this gift be posted at all: approved, on, and with a link to hand over."""
        return bool(self.approved and self.is_active and self.file_url)


class GiftProgram(TenantScopedModel):
    """Chương trình "Quà AI 9h thứ Ba - thứ Năm - thứ Bảy" of one tenant.

    One row per tenant. ``posts_enabled`` is the global stop switch the owner asked for
    (16/12/2026): off means no scheduled post goes to any group, whatever each group's own
    switches say. Turning it off never deletes a schedule, so the week can resume.
    """

    posts_enabled = models.BooleanField(default=True)
    #: Mỗi tuần gửi chủ một link duyệt cho cả 2 bài; off = không soạn lịch, không nhắn.
    weekly_approval_enabled = models.BooleanField(default=True)
    #: Khách trong nhóm kết bạn để nhận quà thì tự đồng ý (anh Sơn 16/12/2026: "mọi người sẽ
    #: kết bạn zalo với em, thì em đồng ý kết bạn với họ để chăm sóc cho phù hợp").
    auto_accept_friends = models.BooleanField(default=True)
    #: Giai đoạn đầu gửi 2-3 quà cho 2-3 phòng ban mỗi lượt để thu hút; sau rút về 1.
    gifts_per_slot = models.PositiveSmallIntegerField(default=1)
    stopped_reason = models.CharField(max_length=200, blank=True)
    last_approval_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant"], name="unique_gift_program_per_tenant")
        ]

    @classmethod
    def for_tenant(cls, tenant) -> GiftProgram:
        program, _ = cls.objects.get_or_create(
            tenant=tenant, defaults={"data_origin": getattr(tenant, "data_origin", "real")}
        )
        return program


class GiftPost(TenantScopedModel):
    """One scheduled gift post: a week, a slot (Tue/Thu/Sat 9:00) and one gift.

    Anh Sơn 16/12/2026 (lần chỉnh thứ hai): 3 lượt một tuần - 9h thứ Ba, thứ Năm, thứ Bảy -
    mỗi lượt MỘT món quà duy nhất ("gửi 2 tin cùng lúc khá phản cảm, cảm giác nhiều quà quá
    sẽ không chân quý"). Link duyệt cả 3 bài gửi anh qua Zalo 15h chiều thứ Hai, nên approval
    nằm trên dòng này chứ không theo từng nhóm: bài đã duyệt thì đăng vào mọi nhóm "Đang chạy"
    + "Tự động gửi".
    """

    class Slot(models.TextChoices):
        TUE = "tue", "Thứ Ba 9h"
        THU = "thu", "Thứ Năm 9h"
        SAT = "sat", "Thứ Bảy 9h"

    class Status(models.TextChoices):
        DRAFT = "draft", "Chờ anh duyệt"
        APPROVED = "approved", "Đã duyệt"
        SENT = "sent", "Đã đăng"
        SKIPPED = "skipped", "Bỏ lượt"

    #: Monday of the week this post belongs to (local date), so a week has at most 3 rows.
    week_start = models.DateField()
    slot = models.CharField(max_length=3, choices=Slot.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    #: Unguessable id in the approval link; the link shows only the two posts, nothing personal.
    approval_token = models.CharField(max_length=43, unique=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    #: Số nhóm đã đăng được / tổng số nhóm đủ điều kiện, để báo cáo tuần.
    posted_groups = models.PositiveIntegerField(default=0)
    #: Vì sao lượt này không đăng (máy tắt lúc 9h, chủ bỏ lượt, chưa duyệt).
    skip_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-week_start", "slot"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "week_start", "slot"], name="unique_gift_post_per_slot"
            )
        ]

    def __str__(self):
        return f"{self.week_start} {self.slot}"


class GiftPostItem(TenantScopedModel):
    """Một món quà trong một lượt gửi: mỗi món là MỘT tin riêng trong nhóm.

    Tách riêng từng tin để người của phòng nào đọc tin của phòng đó, và để khi khách reply
    chữ QUÀ ngay dưới một tin thì biết chính xác họ xin món nào.
    """

    post = models.ForeignKey(GiftPost, on_delete=models.CASCADE, related_name="items")
    gift = models.ForeignKey(GiftItem, on_delete=models.PROTECT, related_name="post_items")
    department = models.CharField(max_length=120, blank=True)
    post_text = models.TextField()
    order = models.PositiveSmallIntegerField(default=1)
    posted_groups = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["post_id", "order"]
        constraints = [
            models.UniqueConstraint(fields=["post", "gift"], name="unique_gift_per_post")
        ]

    def __str__(self):
        return f"{self.post_id}#{self.order} {self.gift_id}"


class GiftRequest(TenantScopedModel):
    """One member asking for a gift ("XIN" under the post) and the hand-over that follows.

    The gift itself is never pushed into a private chat: the assistant invites the member to
    add it as a friend, and the file link only goes out once that member writes first
    (``apps.channels.providers.personal_unofficial`` rule: only answer who wrote first).
    """

    class Status(models.TextChoices):
        ASKED = "asked", "Vừa xin trong nhóm"
        INVITED = "invited", "Đã mời kết bạn (Zalo chặn tin người lạ)"
        DELIVERED = "delivered", "Đã gửi quà riêng"
        FAILED = "failed", "Không gửi được"

    group = models.ForeignKey(
        "zalo_groups.ZaloGroup", on_delete=models.CASCADE, related_name="gift_requests"
    )
    post = models.ForeignKey(
        GiftPost, null=True, blank=True, on_delete=models.SET_NULL, related_name="requests"
    )
    item = models.ForeignKey(
        "GiftPostItem", null=True, blank=True, on_delete=models.SET_NULL, related_name="requests"
    )
    gift = models.ForeignKey(GiftItem, on_delete=models.PROTECT, related_name="requests")
    zalo_uid = models.CharField(max_length=64)
    member_name = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ASKED)
    asked_at = models.DateTimeField(auto_now_add=True)
    invited_at = models.DateTimeField(null=True, blank=True)
    #: Đã reply trong nhóm báo "em gửi quà vào Zalo riêng rồi" (anh Sơn 16/12/2026).
    confirmed_at = models.DateTimeField(null=True, blank=True)
    #: Đã thả tim + chốt một câu sau lời cảm ơn, coi như xong lượt chăm sóc này.
    closed_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-id"]
        indexes = [
            models.Index(fields=["tenant", "zalo_uid", "status"]),
            models.Index(fields=["group", "asked_at"]),
        ]

    def __str__(self):
        return f"{self.member_name or self.zalo_uid} xin {self.gift_id}"
