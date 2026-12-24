from rest_framework import serializers

from common.tenancy import TenantScopedSerializer

from .models import ApprovalQueue, PermissionRule


def _staff_names(serializer, tenant_id) -> dict[str, str]:
    """Cached per serializer instance: one query for a whole list, not one per row."""
    from apps.accounts.models import staff_name_map

    cache = getattr(serializer, "_staff_name_cache", None)
    if cache is None:
        cache = serializer._staff_name_cache = {}
    if tenant_id not in cache:
        cache[tenant_id] = staff_name_map(tenant_id)
    return cache[tenant_id]


def _shadow_map(serializer, tenant_id) -> dict[int, str]:
    """Cached per serializer instance: one query for a whole list, not one per row."""
    from .checker import shadow_map

    cache = getattr(serializer, "_shadow_cache", None)
    if cache is None:
        cache = serializer._shadow_cache = {}
    if tenant_id not in cache:
        cache[tenant_id] = shadow_map(
            PermissionRule.objects.filter(tenant_id=tenant_id, is_active=True)
        )
    return cache[tenant_id]


class PermissionRuleSerializer(TenantScopedSerializer):
    # Name of the rule above this one that already answers every message, so this one never
    # runs ("" = it can be reached). The UI shows it as a warning with a "move to top" button.
    shadowed_by = serializers.SerializerMethodField()

    def get_shadowed_by(self, obj) -> str:
        return _shadow_map(self, obj.tenant_id).get(obj.pk, "")

    class Meta:
        model = PermissionRule
        fields = [
            "id",
            "name",
            "priority",
            "is_active",
            "contact_group",
            "relationship_type",
            "time_range_start",
            "time_range_end",
            "keyword_triggers",
            "action",
            "shadowed_by",
            "data_origin",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "shadowed_by", "created_at", "updated_at"]

    def validate_keyword_triggers(self, value):
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise serializers.ValidationError("keyword_triggers phải là danh sách chuỗi.")
        return value

    def validate(self, attrs):
        start = attrs.get("time_range_start", getattr(self.instance, "time_range_start", None))
        end = attrs.get("time_range_end", getattr(self.instance, "time_range_end", None))
        if (start is None) != (end is None):
            raise serializers.ValidationError("Cần cả giờ bắt đầu và giờ kết thúc.")
        return attrs


class ApprovalSerializer(serializers.ModelSerializer):
    message_text = serializers.CharField(source="message.content", read_only=True, default="")
    contact_name = serializers.CharField(source="contact.display_name", read_only=True, default="")
    is_hot_lead = serializers.BooleanField(
        source="conversation.is_hot_lead", read_only=True, default=False
    )
    hot_lead_keyword = serializers.CharField(
        source="conversation.hot_lead_keyword", read_only=True, default=""
    )
    # Đợt A: the UI shows a person's name, never the raw login ("thu-staff-13").
    owner_staff_name = serializers.SerializerMethodField()

    def get_owner_staff_name(self, obj) -> str:
        return _staff_names(self, obj.tenant_id).get(obj.owner_staff_ref, obj.owner_staff_ref)

    class Meta:
        model = ApprovalQueue
        fields = [
            "id",
            "source",
            "kind",
            "message",
            "message_text",
            "conversation",
            "contact",
            "contact_name",
            "is_hot_lead",
            "hot_lead_keyword",
            "reasons",
            "proposed_response",
            "ai_confidence",
            "status",
            "owner_staff_ref",
            "owner_staff_name",
            "reviewed_by",
            "reviewed_at",
            "modified_response",
            "expires_at",
            "sent_message",
            "send_error",
            "data_origin",
            "created_at",
        ]
        read_only_fields = fields


class ApprovalDecisionSerializer(serializers.Serializer):
    modified_response = serializers.CharField(required=False, allow_blank=False)
    reason = serializers.CharField(required=False, allow_blank=True)
