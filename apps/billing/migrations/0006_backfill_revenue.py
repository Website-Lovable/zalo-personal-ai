"""Orders paid before the revenue ledger existed get their line, so the totals are complete."""

from django.db import migrations


def backfill(apps, schema_editor):
    PaymentOrder = apps.get_model("billing", "PaymentOrder")
    RevenueEntry = apps.get_model("billing", "RevenueEntry")
    last_tier = {}
    paid = PaymentOrder.objects.filter(status="paid", revenue__isnull=True)
    for order in paid.select_related("tenant").order_by("paid_at", "id"):
        previous = last_tier.get(order.tenant_id)
        entry = RevenueEntry.objects.create(
            tenant=order.tenant,
            tenant_name=order.tenant.name,
            data_origin=order.data_origin,
            kind="new" if previous is None else "renew" if previous == order.tier else "change",
            method=order.provider,
            tier=order.tier,
            months=order.months,
            amount_vnd=order.amount_vnd,
            order=order,
            sandbox=order.sandbox,
            period_start=order.period_start,
            period_end=order.period_end,
        )
        # auto_now_add would date old money today.
        RevenueEntry.objects.filter(pk=entry.pk).update(created_at=order.paid_at or order.created_at)
        last_tier[order.tenant_id] = order.tier


class Migration(migrations.Migration):
    dependencies = [("billing", "0005_revenue_grant")]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
