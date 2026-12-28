from rest_framework import serializers

from . import explain
from .models import (
    AIControl,
    AIReplyLog,
    AISkill,
    CommunicationStyle,
    OwnerProfile,
    TenantLLMConfig,
)


class OwnerProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = OwnerProfile
        exclude = ["tenant"]
        read_only_fields = [
            "id",
            "created_at",
            "updated_at",
            "knowledge_site_text",
            "knowledge_site_fetched_at",
            "knowledge_site_error",
        ]


class CommunicationStyleSerializer(serializers.ModelSerializer):
    formality_level = serializers.IntegerField(min_value=1, max_value=10, required=False)

    class Meta:
        model = CommunicationStyle
        exclude = ["tenant"]
        read_only_fields = ["id", "created_at", "updated_at"]


class AIControlSerializer(serializers.ModelSerializer):
    class Meta:
        model = AIControl
        fields = [
            "emergency_stop",
            "stopped_at",
            "stopped_by",
            "stop_reason",
            "resumed_at",
            "disclose_ai_when_asked",
            "handoff_style",
            "speak_as",
            "assistant_name",
            "group_owner_display",
            "group_owner_title",
            "updated_at",
        ]
        read_only_fields = [
            "emergency_stop",
            "stopped_at",
            "stopped_by",
            "stop_reason",
            "resumed_at",
            "updated_at",
        ]


class EmergencyStopSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, max_length=500)


class AIReplyLogSerializer(serializers.ModelSerializer):
    outcome_label = serializers.CharField(source="get_outcome_display", read_only=True)
    decision_label = serializers.SerializerMethodField()
    reasons_text = serializers.SerializerMethodField()
    matched_rule_name = serializers.SerializerMethodField()

    class Meta:
        model = AIReplyLog
        fields = [
            "id",
            "conversation",
            "inbound_message",
            "outcome",
            "decision",
            "reasons",
            "matched_rule",
            "model",
            "confidence",
            "draft",
            "error",
            "output_message",
            "approval",
            "data_origin",
            "created_at",
            "outcome_label",
            "decision_label",
            "reasons_text",
            "matched_rule_name",
        ]
        read_only_fields = fields

    def get_decision_label(self, obj) -> str:
        return explain.DECISIONS.get(obj.decision, obj.decision)

    def get_reasons_text(self, obj) -> list[str]:
        return explain.reasons_text(obj.reasons)

    def get_matched_rule_name(self, obj) -> str:
        return obj.matched_rule.name if obj.matched_rule_id and obj.matched_rule else ""


RELATIONSHIPS = [
    "family",
    "friend",
    "colleague",
    "customer",
    "partner",
    "acquaintance",
    "unknown",
]


class PreviewRequestSerializer(serializers.Serializer):
    """Either an existing conversation, or a test message typed by the owner (Thử AI)."""

    conversation = serializers.IntegerField(required=False)
    text = serializers.CharField(required=False, max_length=2000, trim_whitespace=True)
    channel = serializers.IntegerField(required=False)
    relationship = serializers.ChoiceField(choices=RELATIONSHIPS, required=False, default="unknown")
    contact_name = serializers.CharField(required=False, max_length=100, allow_blank=True)

    def validate(self, attrs):
        if bool(attrs.get("conversation")) == bool(attrs.get("text")):
            raise serializers.ValidationError("Gửi một hội thoại hoặc một tin nhắn thử.")
        return attrs


class PreviewResponseSerializer(serializers.Serializer):
    action = serializers.CharField()
    skip = serializers.BooleanField()
    reasons = serializers.ListField(child=serializers.CharField())
    draft = serializers.CharField(allow_blank=True)
    confidence = serializers.FloatField()
    model = serializers.CharField(allow_blank=True)
    decision_label = serializers.CharField(required=False)
    reasons_text = serializers.ListField(child=serializers.CharField(), required=False)
    image = serializers.BooleanField(required=False)
    song = serializers.BooleanField(required=False)
    reaction = serializers.CharField(required=False, allow_blank=True)


class AISkillUpdateSerializer(serializers.Serializer):
    skill = serializers.ChoiceField(choices=AISkill.choices)
    enabled = serializers.BooleanField(required=False)
    monthly_limit = serializers.IntegerField(required=False, allow_null=True, min_value=0)


class OperatorAISkillUpdateSerializer(serializers.Serializer):
    skill = serializers.ChoiceField(choices=AISkill.choices)
    operator_cap = serializers.IntegerField(required=False, allow_null=True, min_value=0)
    operator_disabled = serializers.BooleanField(required=False)


# "Kết nối AI riêng của khách" (28/12/2026, xem CLAUDE.md và bộ nhớ dự án zalo-byok-llm-design).
NOT_YET_SUPPORTED_LLM_PROVIDERS = {
    TenantLLMConfig.Provider.GEMINI,
    TenantLLMConfig.Provider.AZURE_OPENAI,
    TenantLLMConfig.Provider.COPILOT,
}


class TenantLLMConfigSerializer(serializers.ModelSerializer):
    # Khóa chỉ ghi, không bao giờ trả lại nguyên văn qua API (giống access_token của kênh Zalo).
    api_key = serializers.CharField(write_only=True, required=False, allow_blank=True)
    has_api_key = serializers.SerializerMethodField()

    class Meta:
        model = TenantLLMConfig
        fields = [
            "provider",
            "enabled",
            "api_key",
            "has_api_key",
            "base_url",
            "model_name",
            "last_verified_at",
            "last_verified_ok",
            "last_error_kind",
        ]
        read_only_fields = ["last_verified_at", "last_verified_ok", "last_error_kind"]

    def get_has_api_key(self, obj) -> bool:
        return bool(obj.api_key)

    def validate(self, attrs):
        provider = attrs.get("provider", getattr(self.instance, "provider", None))
        if attrs.get("enabled") and provider in NOT_YET_SUPPORTED_LLM_PROVIDERS:
            raise serializers.ValidationError(
                {"provider": "Nhà cung cấp này sắp hỗ trợ, chưa thể bật."}
            )
        if provider == TenantLLMConfig.Provider.OPENAI_COMPATIBLE:
            base_url = attrs.get("base_url", getattr(self.instance, "base_url", ""))
            model_name = attrs.get("model_name", getattr(self.instance, "model_name", ""))
            if attrs.get("enabled") and not (base_url and model_name):
                raise serializers.ValidationError(
                    "Cổng tương thích OpenAI cần địa chỉ (base_url) và tên model."
                )
        has_key = attrs.get("api_key") or (self.instance and self.instance.api_key)
        if attrs.get("enabled") and not has_key:
            raise serializers.ValidationError({"api_key": "Cần nhập khóa API trước khi bật."})
        return attrs


class TestLLMConnectionSerializer(serializers.Serializer):
    """Thử một cấu hình TRƯỚC khi lưu (nút "Kiểm tra kết nối"): không lưu gì cả."""

    provider = serializers.ChoiceField(choices=TenantLLMConfig.Provider.choices)
    api_key = serializers.CharField()
    base_url = serializers.CharField(required=False, allow_blank=True)
    model_name = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        if attrs["provider"] in NOT_YET_SUPPORTED_LLM_PROVIDERS:
            raise serializers.ValidationError({"provider": "Nhà cung cấp này sắp hỗ trợ."})
        if attrs["provider"] == TenantLLMConfig.Provider.OPENAI_COMPATIBLE and not (
            attrs.get("base_url") and attrs.get("model_name")
        ):
            raise serializers.ValidationError(
                "Cổng tương thích OpenAI cần địa chỉ (base_url) và tên model."
            )
        return attrs
