from rest_framework import serializers

from . import explain
from .models import AIControl, AIReplyLog, AISkill, CommunicationStyle, OwnerProfile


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
