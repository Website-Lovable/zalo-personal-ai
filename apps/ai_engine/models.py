from __future__ import annotations

from django.db import models

from common.fields import EncryptedTextField
from common.models import DataOriginMixin, TenantQuerySet, TimestampMixin


class OwnerProfile(TimestampMixin, DataOriginMixin):
    """Owner intelligence profile (Blueprint B3 #1)."""

    tenant = models.OneToOneField(
        "accounts.Tenant", on_delete=models.CASCADE, related_name="owner_profile"
    )
    # How contacts know the owner (e.g. "Sơn"). The AI uses it when it speaks of the owner;
    # the tenant name is the account's label and may be something else entirely.
    owner_name = models.CharField(max_length=100, blank=True)

    class Gender(models.TextChoices):
        UNKNOWN = "", "Chưa rõ"
        MALE = "male", "Nam"
        FEMALE = "female", "Nữ"

    # Lets the AI pick the right kinship words for the owner (bố/mẹ, anh/chị, ông/bà...).
    owner_gender = models.CharField(
        max_length=10, choices=Gender.choices, blank=True, default=Gender.UNKNOWN
    )
    occupation = models.CharField(max_length=255, blank=True)
    expertise_areas = models.JSONField(default=list, blank=True)
    education = models.TextField(blank=True)
    personality_traits = models.JSONField(default=list, blank=True)
    values_and_beliefs = models.TextField(blank=True)
    communication_preferences = models.JSONField(default=dict, blank=True)
    custom_knowledge = models.TextField(blank=True)
    # Bộ não V5.6: the owner's own website (e.g. https://aitangtoc.com), read weekly by
    # apps/ai_engine/knowledge.py so the AI knows the owner's organisation before any web search.
    knowledge_url = models.URLField(max_length=500, blank=True)
    knowledge_site_text = models.TextField(blank=True)
    knowledge_site_fetched_at = models.DateTimeField(null=True, blank=True)
    knowledge_site_error = models.CharField(max_length=255, blank=True)
    topics_to_avoid = models.JSONField(default=list, blank=True)

    objects = TenantQuerySet.as_manager()


class CommunicationStyle(TimestampMixin, DataOriginMixin):
    """Owner communication style (Blueprint B3 #3)."""

    class EmojiUsage(models.TextChoices):
        NEVER = "never", "Không dùng"
        RARELY = "rarely", "Hiếm khi"
        SOMETIMES = "sometimes", "Thỉnh thoảng"
        OFTEN = "often", "Thường xuyên"

    tenant = models.OneToOneField(
        "accounts.Tenant", on_delete=models.CASCADE, related_name="communication_style"
    )
    formality_level = models.PositiveSmallIntegerField(default=5)  # 1 casual .. 10 formal
    emoji_usage = models.CharField(
        max_length=10, choices=EmojiUsage.choices, default=EmojiUsage.SOMETIMES
    )
    typical_greeting = models.CharField(max_length=255, blank=True)
    typical_farewell = models.CharField(max_length=255, blank=True)
    language_patterns = models.JSONField(default=dict, blank=True)
    sample_messages = models.JSONField(default=list, blank=True)
    tone_by_relationship = models.JSONField(default=dict, blank=True)

    objects = TenantQuerySet.as_manager()


class LLMUsage(models.Model):
    """Token usage per tenant and call (billing for subscription tiers)."""

    tenant = models.ForeignKey("accounts.Tenant", on_delete=models.CASCADE, related_name="+")
    provider = models.CharField(max_length=20)
    model = models.CharField(max_length=100)
    purpose = models.CharField(max_length=50, blank=True)
    # "platform" (our ANTHROPIC_API_KEY, counts against the tenant's plan quota,
    # apps/billing/usage.py) or "tenant" (the tenant's own AI account key, billed to them by
    # their own provider instead — the BYOK API gateway another thread is building). Every
    # call today is "platform"; this column exists so that gateway has somewhere to say
    # otherwise without a second migration.
    key_source = models.CharField(max_length=20, default="platform")
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    cache_read_input_tokens = models.PositiveIntegerField(default=0)
    cache_creation_input_tokens = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.model} {self.input_tokens}/{self.output_tokens}"


class AIControl(TimestampMixin):
    """Per-tenant AI switches: the emergency stop (Blueprint C6 #7) and reply policy."""

    tenant = models.OneToOneField(
        "accounts.Tenant", on_delete=models.CASCADE, related_name="ai_control"
    )
    emergency_stop = models.BooleanField(default=False)
    stopped_at = models.DateTimeField(null=True, blank=True)
    stopped_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    stop_reason = models.CharField(max_length=500, blank=True)
    resumed_at = models.DateTimeField(null=True, blank=True)
    # If the contact sincerely asks whether they talk to a bot, the assistant says it is the
    # owner's assistant. Kept on by default: denying it would deceive the contact.
    disclose_ai_when_asked = models.BooleanField(default=True)

    class HandoffStyle(models.TextChoices):
        # Everyday and affectionate chat is answered like the owner would; only real handoff
        # cases (asks for a person, upset, urgent, money/legal, firm commitment) wait for a
        # person.
        NATURAL = "natural", "Tự nhiên"
        # Previous behaviour: the model hands over whenever it thinks the owner should decide.
        STRICT = "strict", "Thận trọng"

    handoff_style = models.CharField(
        max_length=10, choices=HandoffStyle.choices, default=HandoffStyle.NATURAL
    )

    class SpeakAs(models.TextChoices):
        # The AI writes as if the owner typed the message (Quy chế v3 default).
        OWNER = "owner", "Như chính chủ tài khoản"
        # The AI speaks openly as the owner's assistant ("trợ lý của mẹ"), never as the owner.
        ASSISTANT = "assistant", "Là trợ lý của chủ tài khoản"
        # A second Zalo account added to consult customers (07/12/2026): it introduces itself
        # by the assistant name ("Em là AI - Trợ lý Thầy Sơn"), "em"/"anh/chị" with new
        # contacts (V5.8), then "em"/"anh" or "em"/"chị" once the contact says which.
        CONSULTANT = "consultant", "Trợ lý tư vấn khách (xưng tên trợ lý)"

    speak_as = models.CharField(max_length=10, choices=SpeakAs.choices, default=SpeakAs.OWNER)
    # How the assistant names itself, e.g. "Trợ lý AI của Cô Ưng Quyên". Blank = derived.
    assistant_name = models.CharField(max_length=100, blank=True)
    # Defaults for GROUPS only, so a new group names the owner right without being set by hand
    # (23/12/2026: group VXS greeted real customers as "Trợ lý Zalo AI Son Nguyen" because no
    # group default existed). The 1-1 chat keeps OwnerProfile.owner_name untouched.
    group_owner_display = models.CharField(max_length=100, blank=True)
    group_owner_title = models.CharField(max_length=100, blank=True)

    objects = TenantQuerySet.as_manager()

    def __str__(self):
        return f"AIControl({self.tenant_id}, stop={self.emergency_stop})"

    @classmethod
    def for_tenant(cls, tenant) -> AIControl:
        obj, _ = cls.objects.get_or_create(tenant=tenant)
        return obj


class TenantLLMConfig(TimestampMixin):
    """ "Kết nối AI riêng của khách" (28/12/2026): khách tự cắm khóa API của chính họ thay cho
    khóa mặc định của nền tảng. Lượt dùng AI khi đó tính tiền vào tài khoản nhà cung cấp của
    khách, không tốn gì của nền tảng — nhưng vẫn là lựa chọn kỹ thuật thuần túy, KHÔNG đổi giá
    gói thuê (anh Sơn chốt 28/12/2026, xem bộ nhớ dự án zalo-byok-llm-design).

    Một tenant chỉ có một cấu hình (chốt: theo tenant, chưa theo từng kênh). Khi ``enabled`` và
    dựng provider thành công thì dùng khóa này; nếu không, hoặc lỗi khi gọi thật (hết tiền/sai
    khóa), nền tảng tự rơi về khóa chung — lượt đó tính vào trần lượt AI của khách (chốt #3).
    """

    class Provider(models.TextChoices):
        ANTHROPIC = "anthropic", "Anthropic Claude (khóa riêng)"
        OPENAI = "openai", "OpenAI"
        OPENAI_COMPATIBLE = "openai_compatible", "Cổng tương thích OpenAI (tự nhập địa chỉ)"
        # Đợt B (chưa code): Gemini, Azure OpenAI.
        GEMINI = "gemini", "Google Gemini (sắp hỗ trợ)"
        AZURE_OPENAI = "azure_openai", "Azure OpenAI (sắp hỗ trợ)"
        COPILOT = "copilot", "GitHub Copilot (sắp hỗ trợ)"

    tenant = models.OneToOneField(
        "accounts.Tenant", on_delete=models.CASCADE, related_name="llm_config"
    )
    provider = models.CharField(max_length=20, choices=Provider.choices)
    enabled = models.BooleanField(default=False)
    api_key = EncryptedTextField(blank=True)
    # Chỉ dùng cho openai_compatible (địa chỉ cổng khách tự chọn) và sau này azure_openai.
    base_url = models.URLField(max_length=500, blank=True)
    model_name = models.CharField(max_length=100, blank=True)
    # Kết quả lần bấm "Kiểm tra kết nối" gần nhất (không phải lần gọi thật khi trả lời khách).
    last_verified_at = models.DateTimeField(null=True, blank=True)
    last_verified_ok = models.BooleanField(null=True, blank=True)
    last_error_kind = models.CharField(max_length=20, blank=True)

    objects = TenantQuerySet.as_manager()

    def __str__(self):
        return f"TenantLLMConfig({self.tenant_id}, {self.provider}, enabled={self.enabled})"

    @classmethod
    def for_tenant(cls, tenant) -> TenantLLMConfig:
        obj, _ = cls.objects.get_or_create(
            tenant=tenant, defaults={"provider": cls.Provider.ANTHROPIC}
        )
        return obj


class AIReplyLog(TimestampMixin, DataOriginMixin):
    """One AI pipeline run for one inbound message: what was decided and why."""

    class Outcome(models.TextChoices):
        SENT = "sent", "Đã tự gửi"
        QUEUED_FOR_OWNER = "queued_for_owner", "Chờ chủ gửi"
        RETRY_SCHEDULED = "retry_scheduled", "Chờ gửi lại"
        NEED_APPROVAL = "need_approval", "Chờ duyệt"
        ESCALATED = "escalated", "Chuyển người xử lý"
        NOT_REPLIED = "not_replied", "Không trả lời"
        SKIPPED = "skipped", "Bỏ qua"
        FAILED = "failed", "Lỗi"

    tenant = models.ForeignKey("accounts.Tenant", on_delete=models.CASCADE, related_name="+")
    conversation = models.ForeignKey(
        "conversations.Conversation", on_delete=models.CASCADE, related_name="ai_runs"
    )
    inbound_message = models.OneToOneField(
        "conversations.Message", on_delete=models.CASCADE, related_name="ai_run"
    )
    outcome = models.CharField(max_length=20, choices=Outcome.choices, db_index=True)
    decision = models.CharField(max_length=20, blank=True)  # final permission action
    reasons = models.JSONField(default=list, blank=True)  # machine codes, e.g. sensitive:gia
    matched_rule = models.ForeignKey(
        "permissions.PermissionRule",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    model = models.CharField(max_length=100, blank=True)
    confidence = models.FloatField(null=True, blank=True)
    draft = models.TextField(blank=True)
    # Personal Zalo extras chosen by the model: a reaction on the contact's message and a
    # sticker keyword sent after the text.
    reaction = models.CharField(max_length=20, blank=True)
    sticker = models.CharField(max_length=50, blank=True)
    # Short tags from the model (e.g. price, booking, handoff). Feeds AIVA opportunity signals.
    intents = models.JSONField(default=list, blank=True)
    error = models.CharField(max_length=500, blank=True)
    output_message = models.ForeignKey(
        "conversations.Message",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    approval = models.ForeignKey(
        "permissions.ApprovalQueue",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    objects = TenantQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]


class AISkill(models.TextChoices):
    """Paid AI skills a tenant can switch on or off (V6.0 GĐ2, apps/ai_engine/skills.py)."""

    VISION = "vision", "Xem ảnh"
    VOICE = "voice", "Nghe tin thoại"
    VIDEO = "video", "Xem video"
    WEB_SEARCH = "web_search", "Tra cứu trên mạng"
    DESIGN = "design", "Thiết kế ảnh, thiệp"
    MUSIC = "music", "Sáng tác bài hát (thu âm)"
    CRS_LEADS = "crs_leads", "Gửi khách tiềm năng sang phần mềm quản lý khách"


class AISkillSetting(TimestampMixin):
    """One tenant's choice for one AI skill, inside the caps the operator sets.

    The machine's .env flags stay the outer safety ceiling: a skill switched off there is off
    for every tenant whatever is stored here. ``monthly_limit`` is the tenant's own cap,
    ``operator_cap`` the operator's (staff) cap; the lower one applies, null = none.
    """

    tenant = models.ForeignKey("accounts.Tenant", on_delete=models.CASCADE, related_name="+")
    skill = models.CharField(max_length=20, choices=AISkill.choices)
    enabled = models.BooleanField(default=True)
    monthly_limit = models.PositiveIntegerField(null=True, blank=True)
    operator_cap = models.PositiveIntegerField(null=True, blank=True)
    operator_disabled = models.BooleanField(default=False)

    objects = TenantQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "skill"], name="uniq_ai_skill_per_tenant")
        ]

    def __str__(self):
        return f"{self.skill}@{self.tenant_id}"


class AISkillUsage(models.Model):
    """How many times a skill was used by a tenant in a calendar month (local time)."""

    tenant = models.ForeignKey("accounts.Tenant", on_delete=models.CASCADE, related_name="+")
    skill = models.CharField(max_length=20, choices=AISkill.choices)
    month = models.DateField()  # first day of the month
    count = models.PositiveIntegerField(default=0)

    objects = TenantQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "skill", "month"], name="uniq_ai_skill_usage_month"
            )
        ]

    def __str__(self):
        return f"{self.skill}@{self.tenant_id} {self.month:%m/%Y}: {self.count}"
