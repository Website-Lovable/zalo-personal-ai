from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ai_engine", "0008_reply_reaction_sticker"),
    ]

    operations = [
        migrations.AlterField(
            model_name="aicontrol",
            name="speak_as",
            field=models.CharField(
                choices=[
                    ("owner", "Như chính chủ tài khoản"),
                    ("assistant", "Là trợ lý của chủ tài khoản"),
                    ("consultant", "Trợ lý tư vấn khách (xưng tên trợ lý)"),
                ],
                default="owner",
                max_length=10,
            ),
        ),
    ]
