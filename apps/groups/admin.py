from django.contrib import admin

from .models import GroupMessage, GroupReplyDraft, ZaloGroup


@admin.register(ZaloGroup)
class ZaloGroupAdmin(admin.ModelAdmin):
    list_display = ["name", "tenant", "channel", "status", "member_count", "data_origin"]
    list_filter = ["status", "industry", "data_origin"]
    search_fields = ["name", "zalo_group_id"]


@admin.register(GroupMessage)
class GroupMessageAdmin(admin.ModelAdmin):
    list_display = ["group", "direction", "from_name", "mentions_me", "zalo_timestamp"]
    list_filter = ["direction", "mentions_me", "replies_to_me"]


@admin.register(GroupReplyDraft)
class GroupReplyDraftAdmin(admin.ModelAdmin):
    list_display = ["group", "status", "mention_name", "created_at"]
    list_filter = ["status"]
