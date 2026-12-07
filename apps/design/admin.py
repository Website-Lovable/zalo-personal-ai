from django.contrib import admin

from .models import DesignImage


@admin.register(DesignImage)
class DesignImageAdmin(admin.ModelAdmin):
    list_display = ("id", "tenant", "kind", "title", "status", "provider", "created_at")
    list_filter = ("status", "kind", "provider", "data_origin")
    search_fields = ("title", "text", "scene")
