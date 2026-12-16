from django.contrib import admin

from .models import GiftItem


@admin.register(GiftItem)
class GiftItemAdmin(admin.ModelAdmin):
    list_display = ("code", "title", "department", "approved", "is_active", "posted_count")
    list_filter = ("tenant", "approved", "is_active", "department")
    search_fields = ("code", "title", "topic")
