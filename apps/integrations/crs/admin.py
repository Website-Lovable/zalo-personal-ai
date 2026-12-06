from django.contrib import admin

from .models import CRSLead, CRSSettings


@admin.register(CRSSettings)
class CRSSettingsAdmin(admin.ModelAdmin):
    list_display = ["tenant", "enabled", "adapter", "test_mode", "source_label", "notify_channel"]
    list_filter = ["enabled", "adapter", "test_mode"]


@admin.register(CRSLead)
class CRSLeadAdmin(admin.ModelAdmin):
    list_display = [
        "captured_at",
        "tenant",
        "phone",
        "full_name",
        "action",
        "status",
        "notify_status",
        "data_origin",
    ]
    list_filter = ["status", "action", "adapter", "data_origin"]
    search_fields = ["phone", "full_name", "crs_lead_id"]
    readonly_fields = [f.name for f in CRSLead._meta.fields]

    def has_add_permission(self, request):
        return False
