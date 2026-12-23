from rest_framework import serializers

from apps.channels.identity import channel_identity
from common.tenancy import TenantScopedSerializer

from .models import Conversation, ConversationNote, Message, PendingOwnerSend


class ConversationSerializer(TenantScopedSerializer):
    contact_name = serializers.CharField(source="contact.display_name", read_only=True)
    assigned_to_name = serializers.CharField(source="assigned_to.username", read_only=True)
    # Filled from annotations of the list query (None when the object was loaded otherwise).
    last_message = serializers.SerializerMethodField()
    channel_identity = serializers.SerializerMethodField()

    def get_channel_identity(self, obj) -> dict:
        return channel_identity(obj.channel)

    def get_last_message(self, obj) -> dict | None:
        direction = getattr(obj, "last_direction", None)
        if direction is None:
            return None
        return {
            "text": getattr(obj, "last_text", "") or "",
            "direction": direction,
            "is_ai_generated": bool(getattr(obj, "last_is_ai", False)),
            "message_type": getattr(obj, "last_type", "") or "",
        }

    class Meta:
        model = Conversation
        fields = [
            "id",
            "channel",
            "channel_identity",
            "contact",
            "contact_name",
            "status",
            "last_message_at",
            "ai_enabled",
            "human_takeover",
            "takeover_by",
            "takeover_at",
            "takeover_until",
            "assigned_to",
            "assigned_to_name",
            "is_hot_lead",
            "data_origin",
            "created_at",
            "updated_at",
            "last_message",
        ]
        read_only_fields = [
            "id",
            "last_message_at",
            "takeover_by",
            "takeover_at",
            "takeover_until",
            "is_hot_lead",
            "created_at",
            "updated_at",
        ]

    def validate(self, attrs):
        channel = attrs.get("channel", getattr(self.instance, "channel", None))
        contact = attrs.get("contact", getattr(self.instance, "contact", None))
        if channel and contact and contact.channel_id != channel.pk:
            raise serializers.ValidationError({"contact": "Liên hệ không thuộc kênh này."})
        return attrs


class ConversationNoteSerializer(serializers.ModelSerializer):
    author_name = serializers.SerializerMethodField()

    class Meta:
        model = ConversationNote
        fields = ["id", "conversation", "author", "author_name", "body", "created_at"]
        read_only_fields = ["id", "conversation", "author", "author_name", "created_at"]

    def get_author_name(self, obj) -> str:
        if obj.author is None:
            return ""
        return obj.author.get_full_name() or obj.author.username

    def validate_body(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Ghi chú trống.")
        return value


class MessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Message
        fields = [
            "id",
            "conversation",
            "direction",
            "content",
            "message_type",
            "is_ai_generated",
            "ai_confidence",
            "was_approved",
            "approved_by",
            "zalo_message_id",
            "zalo_timestamp",
            "data_origin",
            "created_at",
        ]
        read_only_fields = fields


class PendingOwnerSendSerializer(serializers.ModelSerializer):
    # Who the owner must send it to, and what the customer wrote: without these the owner
    # cannot tell which Zalo chat the draft belongs in.
    contact_name = serializers.CharField(
        source="conversation.contact.display_name", read_only=True, default=""
    )
    customer_text = serializers.CharField(source="reply_to.content", read_only=True, default="")

    class Meta:
        model = PendingOwnerSend
        fields = [
            "id",
            "channel",
            "conversation",
            "contact_name",
            "reply_to",
            "customer_text",
            "draft_text",
            "status",
            "handled_by",
            "handled_at",
            "data_origin",
            "created_at",
        ]
        read_only_fields = fields


class ReplySerializer(serializers.Serializer):
    text = serializers.CharField(max_length=2000)


class TakeoverSerializer(serializers.Serializer):
    minutes = serializers.IntegerField(required=False, min_value=1, max_value=60 * 24 * 30)
