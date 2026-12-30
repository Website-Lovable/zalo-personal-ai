from django.contrib import admin

from .models import PaymentOrder, PlanGrant, RevenueEntry


@admin.register(PaymentOrder)
class PaymentOrderAdmin(admin.ModelAdmin):
    list_display = ("order_code", "tenant", "tier", "months", "amount_vnd", "status", "sandbox")
    list_filter = ("status", "tier", "sandbox", "data_origin")
    search_fields = ("order_code", "provider_txn_no", "tenant__name")
    readonly_fields = [f.name for f in PaymentOrder._meta.fields]


class _ReadOnly(admin.ModelAdmin):
    """Money records are written by the app (which also logs who did it), never by hand."""

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(RevenueEntry)
class RevenueEntryAdmin(_ReadOnly):
    list_display = ("created_at", "tenant_name", "kind", "tier", "amount_vnd", "method")
    list_filter = ("kind", "method", "sandbox", "data_origin")


@admin.register(PlanGrant)
class PlanGrantAdmin(_ReadOnly):
    list_display = ("tenant_name", "tier", "ends_at", "ended_at", "end_reason")
