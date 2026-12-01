from django.contrib import admin

from .models import KPISetting


@admin.register(KPISetting)
class KPISettingAdmin(admin.ModelAdmin):
    list_display = ("tenant", "enabled", "thresholds_approved", "updated_at")
    readonly_fields = ("periods", "created_at", "updated_at")
