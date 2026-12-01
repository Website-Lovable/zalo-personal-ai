from django.contrib import admin

from .models import PaymentOrder


@admin.register(PaymentOrder)
class PaymentOrderAdmin(admin.ModelAdmin):
    list_display = ("order_code", "tenant", "tier", "months", "amount_vnd", "status", "sandbox")
    list_filter = ("status", "tier", "sandbox", "data_origin")
    search_fields = ("order_code", "provider_txn_no", "tenant__name")
    readonly_fields = [f.name for f in PaymentOrder._meta.fields]
