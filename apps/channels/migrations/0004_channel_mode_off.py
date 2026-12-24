from django.db import migrations, models


def off_to_assist(apps, schema_editor):
    """Rolling back: code before this migration would *send* on any mode it does not know."""
    apps.get_model("zalo_channels", "Channel").objects.filter(mode="off").update(mode="assist")


class Migration(migrations.Migration):
    dependencies = [
        ("zalo_channels", "0003_channel_deleted_at"),
    ]

    operations = [
        migrations.AlterField(
            model_name="channel",
            name="mode",
            field=models.CharField(
                choices=[
                    ("auto", "Tự động gửi"),
                    ("assist", "Soạn sẵn, chủ tự gửi"),
                    ("off", "Tắt AI"),
                ],
                default="auto",
                max_length=10,
            ),
        ),
        migrations.RunPython(migrations.RunPython.noop, off_to_assist),
    ]
