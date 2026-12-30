"""Contacts nobody set now follow the channel's mode (owner, 30/12/2026).

Until now every new contact was stored as "Cần duyệt", so choosing "Tự trả lời" on a channel
still only produced drafts. Contacts whose "Cần duyệt" a person saved in the app (audit log)
keep it; the rest move to "follow_channel".
"""

from django.db import migrations, models

OLD = "need_approval"
NEW = "follow_channel"


def _chosen_by_hand(apps) -> set[int]:
    AuditLog = apps.get_model("common", "AuditLog")
    ids = AuditLog.objects.filter(
        model_name="contacts.Contact",
        action__in=["contact.created", "contact.updated"],
        changes__reply_permission=OLD,
    ).values_list("object_id", flat=True)
    return {int(i) for i in ids if str(i).isdigit()}


def forwards(apps, schema_editor):
    Contact = apps.get_model("contacts", "Contact")
    Contact.objects.filter(reply_permission=OLD).exclude(pk__in=_chosen_by_hand(apps)).update(
        reply_permission=NEW
    )


def backwards(apps, schema_editor):
    Contact = apps.get_model("contacts", "Contact")
    Contact.objects.filter(reply_permission=NEW).update(reply_permission=OLD)


class Migration(migrations.Migration):
    dependencies = [
        ("contacts", "0002_contact_is_follower_contact_last_synced_at"),
        ("common", "__first__"),
    ]

    operations = [
        migrations.AlterField(
            model_name="contact",
            name="reply_permission",
            field=models.CharField(
                choices=[
                    ("follow_channel", "Theo chế độ kênh"),
                    ("auto_reply", "Tự động trả lời"),
                    ("need_approval", "Cần duyệt"),
                    ("do_not_reply", "Không trả lời"),
                ],
                default="follow_channel",
                max_length=20,
            ),
        ),
        migrations.RunPython(forwards, backwards),
    ]
