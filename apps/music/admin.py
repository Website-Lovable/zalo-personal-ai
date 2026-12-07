from django.contrib import admin

from .models import Song


@admin.register(Song)
class SongAdmin(admin.ModelAdmin):
    list_display = ("id", "tenant", "title", "status", "provider", "seconds", "created_at")
    list_filter = ("status", "provider", "data_origin")
    search_fields = ("title", "style", "lyrics")
