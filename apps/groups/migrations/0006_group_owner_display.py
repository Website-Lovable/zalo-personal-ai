from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("zalo_groups", "0005_group_owner_title"),
    ]

    operations = [
        migrations.AddField(
            model_name="zalogroup",
            name="owner_display",
            field=models.CharField(blank=True, max_length=120),
        ),
    ]
