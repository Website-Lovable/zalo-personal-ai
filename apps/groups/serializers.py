"""Serializers for the ``apps.groups`` API (Nhóm Zalo)."""

from __future__ import annotations

from rest_framework import serializers

from apps.channels.identity import channel_identity

from .models import GroupMessage, GroupReplyDraft, ZaloGroup


class ZaloGroupSerializer(serializers.ModelSerializer):
    channel = serializers.PrimaryKeyRelatedField(read_only=True)
    channel_name = serializers.CharField(source="channel.name", read_only=True)
    channel_identity = serializers.SerializerMethodField()
    # Annotated by ``ZaloGroupViewSet.get_queryset``; 0/None when the row was built elsewhere
    # (e.g. the sync action's own response), so the field never breaks a serializer call.
    pending_drafts = serializers.SerializerMethodField()
    last_sent_at = serializers.SerializerMethodField()

    def get_channel_identity(self, obj) -> dict:
        return channel_identity(obj.channel)

    def get_pending_drafts(self, obj) -> int:
        return getattr(obj, "pending_drafts", 0) or 0

    def get_last_sent_at(self, obj) -> str | None:
        value = getattr(obj, "last_sent_at", None)
        return serializers.DateTimeField().to_representation(value) if value else None

    class Meta:
        model = ZaloGroup
        fields = [
            "id",
            "channel",
            "channel_name",
            "channel_identity",
            "zalo_group_id",
            "name",
            "status",
            "member_count",
            "industry",
            "assistant_name",
            "owner_title",
            "owner_display",
            "max_replies_per_day",
            "max_replies_per_hour",
            "auto_send",
            "enabled_by",
            "enabled_at",
            "introduced_at",
            "is_test",
            "removed_at",
            "data_origin",
            "created_at",
            "updated_at",
            "pending_drafts",
            "last_sent_at",
        ]
        read_only_fields = [
            "id",
            "channel",
            "zalo_group_id",
            "member_count",
            "status",
            "auto_send",
            "enabled_by",
            "enabled_at",
            "introduced_at",
            "removed_at",
            "data_origin",
            "created_at",
            "updated_at",
        ]


class GroupMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = GroupMessage
        fields = [
            "id",
            "group",
            "direction",
            "from_zalo_uid",
            "from_name",
            "text",
            "mentions_me",
            "replies_to_me",
            "quote_msg_id",
            "zalo_timestamp",
        ]
        read_only_fields = fields


class GroupReplyDraftSerializer(serializers.ModelSerializer):
    """One reply draft, with everything the review card needs to say *which group* it goes
    to, who asked and when, and — once handled — who sent it (a person or auto-send)."""

    group_name = serializers.SerializerMethodField()
    group_status = serializers.CharField(source="group.status", read_only=True)
    group_auto_send = serializers.BooleanField(source="group.auto_send", read_only=True)
    trigger_text = serializers.CharField(source="trigger_message.text", read_only=True)
    trigger_from_name = serializers.CharField(source="trigger_message.from_name", read_only=True)
    trigger_at = serializers.SerializerMethodField()
    handled_by_name = serializers.SerializerMethodField()
    sent_by = serializers.SerializerMethodField()
    hold_reason = serializers.SerializerMethodField()

    def get_group_name(self, obj) -> str:
        return obj.group.name or f"Nhóm {obj.group.zalo_group_id}"

    def get_trigger_at(self, obj) -> str | None:
        msg = obj.trigger_message
        value = msg.zalo_timestamp or msg.created_at
        return serializers.DateTimeField().to_representation(value) if value else None

    def get_handled_by_name(self, obj) -> str:
        user = obj.handled_by
        if user is None:
            return ""
        return user.get_full_name() or user.username

    def get_sent_by(self, obj) -> str:
        """``auto`` = sent by the group's auto-send switch, ``human`` = a person pressed Gửi,
        ``""`` = not sent (yet)."""
        if obj.status != GroupReplyDraft.Status.SENT:
            return ""
        return "human" if obj.handled_by_id else "auto"

    def get_hold_reason(self, obj) -> str:
        # Added by the backend auto-send fix (``GroupReplyDraft.hold_reason``); read defensively
        # so this serializer works on databases migrated before or after that field lands.
        return getattr(obj, "hold_reason", "") or ""

    class Meta:
        model = GroupReplyDraft
        fields = [
            "id",
            "group",
            "group_name",
            "group_status",
            "group_auto_send",
            "trigger_message",
            "trigger_text",
            "trigger_from_name",
            "trigger_at",
            "draft_text",
            "mention_uid",
            "mention_name",
            "status",
            "handled_by",
            "handled_by_name",
            "handled_at",
            "sent_by",
            "hold_reason",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "group",
            "group_name",
            "trigger_message",
            "trigger_text",
            "trigger_from_name",
            "mention_uid",
            "mention_name",
            "status",
            "handled_by",
            "handled_at",
            "created_at",
        ]
