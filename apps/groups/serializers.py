"""Serializers for the ``apps.groups`` API (Nhóm Zalo)."""

from __future__ import annotations

from rest_framework import serializers

from .models import GroupMessage, GroupReplyDraft, ZaloGroup


class ZaloGroupSerializer(serializers.ModelSerializer):
    channel = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = ZaloGroup
        fields = [
            "id",
            "channel",
            "zalo_group_id",
            "name",
            "status",
            "member_count",
            "industry",
            "assistant_name",
            "max_replies_per_day",
            "max_replies_per_hour",
            "auto_send",
            "enabled_by",
            "enabled_at",
            "removed_at",
            "data_origin",
            "created_at",
            "updated_at",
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
    group_name = serializers.CharField(source="group.name", read_only=True)
    trigger_text = serializers.CharField(source="trigger_message.text", read_only=True)
    trigger_from_name = serializers.CharField(source="trigger_message.from_name", read_only=True)

    class Meta:
        model = GroupReplyDraft
        fields = [
            "id",
            "group",
            "group_name",
            "trigger_message",
            "trigger_text",
            "trigger_from_name",
            "draft_text",
            "mention_uid",
            "mention_name",
            "status",
            "handled_by",
            "handled_at",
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
