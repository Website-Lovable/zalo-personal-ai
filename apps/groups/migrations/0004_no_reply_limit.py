from django.db import migrations, models


def clear_limits(apps, schema_editor):
    # Owner's decision (03/12): no cap on replies; 0 now means "unlimited".
    apps.get_model("zalo_groups", "ZaloGroup").objects.update(
        max_replies_per_hour=0, max_replies_per_day=0
    )


class Migration(migrations.Migration):
    dependencies = [("zalo_groups", "0003_groupreplydraft_hold_reason")]

    operations = [
        migrations.AlterField(
            model_name="zalogroup",
            name="max_replies_per_hour",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AlterField(
            model_name="zalogroup",
            name="max_replies_per_day",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.RunPython(clear_limits, migrations.RunPython.noop),
    ]
