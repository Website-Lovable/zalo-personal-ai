from django.db import models

from common.fields import EncryptedTextField
from common.models import TenantScopedModel


class CRSSettings(TenantScopedModel):
    """Per-tenant delivery of new leads: push to a CRS (``enabled``) and e-mail
    (``notify_email``). A lead is always recorded in the app; nothing leaves it until one of
    the two is on."""

    class Adapter(models.TextChoices):
        MOCK = "mock", "Giả lập (chạy thử, không gửi đi đâu)"
        WEBHOOK = "webhook", "Webhook (POST JSON có chữ ký)"
        EXTERNAL_LEADS = "external_leads", "CRS aitangtoc.com (API external-leads)"
        ZALOBOT = "zalobot", "CRS aitangtoc.com - pilot Zalobot (API zalobot)"

    enabled = models.BooleanField(default=False)
    adapter = models.CharField(max_length=20, choices=Adapter.choices, default=Adapter.MOCK)
    # Test mode: only demo leads (sample lead) leave the app, real ones are held. Turn off once
    # the CRS test run is approved.
    test_mode = models.BooleanField(default=True)
    webhook_url = models.URLField(blank=True)
    webhook_secret = EncryptedTextField(blank=True)
    source_label = models.CharField(max_length=100, default="Zalo OA")
    # Where the owner gets the lead summary on Zalo: the sending channel of this tenant and the
    # Zalo user id to notify. On a personal channel the id may be the owner's main account when
    # it is connected as another channel of this tenant (Zalo refuses a message to oneself);
    # any other id must have chatted with the sending account. Email otherwise.
    notify_channel = models.ForeignKey(
        "zalo_channels.Channel", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    notify_zalo_user_id = models.CharField(max_length=100, blank=True)
    notify_email = models.BooleanField(default=True)
    # Comma-separated; empty = the e-mail of every active owner of the tenant.
    email_recipients = models.CharField(max_length=500, blank=True)

    class Meta:
        verbose_name = "Cấu hình CRS"
        verbose_name_plural = "Cấu hình CRS"
        constraints = [models.UniqueConstraint(fields=["tenant"], name="uniq_crs_settings")]

    def __str__(self):
        return f"CRS {self.tenant_id} ({self.adapter}, {'bật' if self.enabled else 'tắt'})"


class CRSLead(TenantScopedModel):
    """One lead push (create or note update) and its delivery state. Also the audit trail."""

    class Status(models.TextChoices):
        PENDING = "pending", "Chờ gửi"
        SENT = "sent", "Đã gửi"
        FAILED = "failed", "Lỗi"
        HELD = "held", "Giữ lại"
        SAVED = "saved", "Đã lưu"  # recorded here, no CRS connected

    class Action(models.TextChoices):
        CREATED = "created", "Tạo mới"
        UPDATED = "updated", "Cập nhật ghi chú"

    channel = models.ForeignKey(
        "zalo_channels.Channel", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    conversation = models.ForeignKey(
        "conversations.Conversation",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    contact = models.ForeignKey(
        "contacts.Contact", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    source_message = models.OneToOneField(
        "conversations.Message",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    phone = models.CharField(max_length=20, db_index=True)
    full_name = models.CharField(max_length=255, blank=True)
    company = models.CharField(max_length=255, blank=True)
    role = models.CharField(max_length=255, blank=True)
    need_group = models.CharField(max_length=255, blank=True)
    call_now = models.BooleanField(default=False)
    field = models.CharField(max_length=500, blank=True)
    scale = models.CharField(max_length=500, blank=True)
    problem = models.CharField(max_length=500, blank=True)
    summary = models.CharField(max_length=500, blank=True)
    # Zalobot pilot (in-house AI training): what the consult asks one item at a time.
    department = models.CharField(max_length=255, blank=True)
    headcount = models.CharField(max_length=255, blank=True)
    timeline = models.CharField(max_length=255, blank=True)
    # What the contact wants next: "" | booking | human | quote | declined.
    next_step = models.CharField(max_length=20, blank=True)
    # Handoff to sales in the CRS (adapter zalobot): "" | sent | failed:<reason>, CRS task id.
    handoff_status = models.CharField(max_length=200, blank=True)
    crs_task_id = models.CharField(max_length=100, blank=True)
    source = models.CharField(max_length=100)
    transcript = models.TextField(blank=True)
    captured_at = models.DateTimeField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    action = models.CharField(max_length=10, choices=Action.choices, blank=True)
    adapter = models.CharField(max_length=20, blank=True)
    crs_lead_id = models.CharField(max_length=100, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.CharField(max_length=500, blank=True)
    notify_status = models.CharField(max_length=200, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]
        verbose_name = "Lead gửi CRS"
        verbose_name_plural = "Lead gửi CRS"
        indexes = [models.Index(fields=["tenant", "phone"])]

    def __str__(self):
        return f"{self.phone} {self.full_name} ({self.get_status_display()})"


class LeadApiKey(TenantScopedModel):
    """Read-only key for the customer's own tools (AI assistant, n8n, Make...) to fetch
    this tenant's leads at ``/api/v1/leads/``. Only the SHA-256 of the key is stored."""

    name = models.CharField(max_length=100)
    prefix = models.CharField(max_length=12)  # shown in the list to tell keys apart
    key_hash = models.CharField(max_length=64, unique=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]
        verbose_name = "Khóa API lấy lead"
        verbose_name_plural = "Khóa API lấy lead"

    def __str__(self):
        return f"{self.name} ({self.prefix}…)"
