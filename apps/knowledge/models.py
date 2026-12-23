"""Kho tri thức riêng của từng khách: nguồn họ khai báo và tài liệu đọc được từ đó.

Anh Sơn 23/12/2026: khách AIVA (tenant #12) bật nhóm Zalo thì máy đem quà của CHỦ ứng dụng ra
gửi, vì trước đây kho quà chỉ nạp được bằng lệnh CLI của người vận hành. Khách nào đăng ký thì
phải dùng kho của chính họ, và họ giữ kho ở Google Drive, Notion, blog hoặc trên ổ cứng.

Nên mỗi tenant tự khai báo nguồn của mình (``KnowledgeSource``) hoặc tải file lên, máy đọc về
thành ``KnowledgeDoc``. Cả hai model đều ``TenantScopedModel``: không có đường nào đọc chéo
tenant (CLAUDE.md quy tắc 1).
"""

from __future__ import annotations

from django.db import models

from common.models import TenantScopedModel


class SourceKind(models.TextChoices):
    WEB = "web", "Trang web / blog"
    RSS = "rss", "RSS của blog"
    NOTION = "notion", "Trang Notion công khai"
    DRIVE = "drive", "Thư mục Google Drive công khai"
    UPLOAD = "upload", "File tải lên"


#: Nguồn lấy bằng đường mạng (phải có link); ``upload`` thì file nằm trên chính máy.
LINK_KINDS = (SourceKind.WEB, SourceKind.RSS, SourceKind.NOTION, SourceKind.DRIVE)


class KnowledgeSource(TenantScopedModel):
    """Một nơi khách để kho tri thức của họ.

    ``url`` là địa chỉ công khai: máy chỉ đọc, không đăng nhập hộ khách và không giữ mật khẩu
    của họ. Nguồn ``upload`` không có url - tài liệu vào thẳng bằng nút tải file.
    """

    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=10, choices=SourceKind.choices)
    url = models.URLField(max_length=500, blank=True)
    is_active = models.BooleanField(default=True)
    #: Tài liệu từ nguồn này được đem ra làm quà tặng trong nhóm Zalo hay chỉ để AI tham khảo.
    use_as_gifts = models.BooleanField(default=False)
    #: Phòng ban / nhóm khách mặc định cho tài liệu của nguồn này ("Kinh doanh", "Marketing").
    department = models.CharField(max_length=120, blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    #: Lý do (tiếng Việt) lần đọc gần nhất hỏng, để hiện thẳng cho khách sửa link.
    last_error = models.CharField(max_length=255, blank=True)
    doc_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "kind", "url"],
                condition=~models.Q(url=""),
                name="unique_knowledge_source_url_per_tenant",
            )
        ]
        indexes = [models.Index(fields=["tenant", "is_active"])]

    def __str__(self):
        return f"{self.name} ({self.get_kind_display()})"

    @property
    def needs_url(self) -> bool:
        return self.kind in LINK_KINDS


class KnowledgeDoc(TenantScopedModel):
    """Một tài liệu đọc được từ nguồn, hoặc một file khách tải lên.

    ``text`` là chữ thuần đã bóc khỏi HTML, để AI đọc mà không tốn lượt gọi LLM. ``file`` chỉ
    có với tài liệu tải lên hoặc tải về được, và là thứ đem gửi kèm cho khách khi trao quà.
    """

    source = models.ForeignKey(
        KnowledgeSource,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="docs",
    )
    title = models.CharField(max_length=300)
    url = models.URLField(max_length=500, blank=True)
    #: Mô tả ngắn khách tự ghi, hoặc câu đầu của tài liệu.
    summary = models.CharField(max_length=500, blank=True)
    text = models.TextField(blank=True)
    file = models.FileField(upload_to="knowledge/", blank=True, max_length=255)
    department = models.CharField(max_length=120, blank=True)
    #: Khóa nhận ra tài liệu đã đọc lần trước, để đọc lại không sinh bản trùng.
    external_key = models.CharField(max_length=300, blank=True)
    #: Nội dung lần đọc trước, để biết tài liệu có đổi hay không.
    content_hash = models.CharField(max_length=64, blank=True)
    is_active = models.BooleanField(default=True)
    #: Khách đã duyệt cho đem tài liệu này ra làm quà. Mặc định chưa: CLAUDE.md quy tắc 3 -
    #: nội dung gửi ra ngoài phải có người duyệt.
    approved_as_gift = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["source", "external_key"],
                condition=~models.Q(external_key=""),
                name="unique_knowledge_doc_key_per_source",
            )
        ]
        indexes = [
            models.Index(fields=["tenant", "is_active"]),
            models.Index(fields=["tenant", "approved_as_gift"]),
        ]

    def __str__(self):
        return self.title[:80]
