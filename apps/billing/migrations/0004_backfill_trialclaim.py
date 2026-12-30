"""Tenants that already had their trial before TrialClaim existed must not get another one."""

from django.db import migrations


def backfill(apps, schema_editor):
    from apps.billing.trial_claims import identifiers

    Tenant = apps.get_model("accounts", "Tenant")
    TrialClaim = apps.get_model("billing", "TrialClaim")
    User = apps.get_model("accounts", "User")
    for tenant in Tenant.objects.all().iterator():
        billing = (tenant.settings or {}).get("billing") or {}
        if not billing.get("trial_started_at"):
            continue
        for kind, digest in identifiers(tenant.pk, user_model=User):
            TrialClaim.objects.get_or_create(kind=kind, digest=digest)


class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0003_trialclaim"),
        ("accounts", "0003_alter_user_role_staffinvite_channelmember"),
    ]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
