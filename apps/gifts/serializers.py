from __future__ import annotations

from rest_framework import serializers

from .models import GiftPost, GiftPostItem, GiftProgram, GiftRequest


class GiftPostItemSerializer(serializers.ModelSerializer):
    gift_code = serializers.CharField(source="gift.code", read_only=True)
    gift_title = serializers.CharField(source="gift.title", read_only=True)
    gift_url = serializers.CharField(source="gift.file_url", read_only=True)

    class Meta:
        model = GiftPostItem
        fields = [
            "id",
            "order",
            "department",
            "post_text",
            "gift_code",
            "gift_title",
            "gift_url",
            "posted_groups",
        ]
        read_only_fields = fields


class GiftPostSerializer(serializers.ModelSerializer):
    slot_label = serializers.CharField(source="get_slot_display", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    items = GiftPostItemSerializer(many=True, read_only=True)

    class Meta:
        model = GiftPost
        fields = [
            "id",
            "week_start",
            "slot",
            "slot_label",
            "status",
            "status_label",
            "items",
            "approved_at",
            "sent_at",
            "posted_groups",
            "skip_reason",
        ]
        read_only_fields = fields


class GiftRequestSerializer(serializers.ModelSerializer):
    group_name = serializers.CharField(source="group.name", read_only=True)
    gift_code = serializers.CharField(source="gift.code", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = GiftRequest
        fields = [
            "id",
            "group_name",
            "gift_code",
            "member_name",
            "status",
            "status_label",
            "asked_at",
            "invited_at",
            "delivered_at",
            "note",
        ]
        read_only_fields = fields


class GiftProgramSerializer(serializers.ModelSerializer):
    class Meta:
        model = GiftProgram
        fields = [
            "posts_enabled",
            "weekly_approval_enabled",
            "gifts_per_slot",
            "auto_accept_friends",
            "stopped_reason",
        ]
