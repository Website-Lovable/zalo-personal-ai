"""Operator tool: hand a channel connected under the wrong tenant to the right one.

    python manage.py move_channel_to_tenant <channel_id> <tenant_slug> [--drop-history] --yes

Without ``--yes`` it only prints what would move (dry run).
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import Tenant
from apps.channels.models import Channel
from apps.channels.services import _collect_channel_rows, move_channel_to_tenant


class Command(BaseCommand):
    help = "Move a channel and its contacts/conversations to another tenant."

    def add_arguments(self, parser):
        parser.add_argument("channel_id", type=int)
        parser.add_argument("tenant_slug")
        parser.add_argument("--drop-history", action="store_true")
        parser.add_argument("--yes", action="store_true", help="apply (default: dry run)")

    def handle(self, channel_id, tenant_slug, drop_history, yes, **options):
        channel = Channel.objects.select_related("tenant").filter(pk=channel_id).first()
        if channel is None:
            raise CommandError(f"channel {channel_id} not found")
        target = Tenant.objects.filter(slug=tenant_slug).first()
        if target is None:
            raise CommandError(f"tenant {tenant_slug!r} not found")
        if target.pk == channel.tenant_id:
            raise CommandError("channel already belongs to this tenant")
        self.stdout.write(
            f"Channel {channel.pk} '{channel.name}': tenant {channel.tenant.slug} -> {target.slug}"
        )
        if not yes:
            with transaction.atomic():
                rows = _collect_channel_rows(channel)
            for model, pks in sorted(rows.items(), key=lambda kv: kv[0]._meta.label):
                self.stdout.write(f"  {model._meta.label}: {len(pks)}")
            self.stdout.write("Dry run. Add --yes to apply.")
            return
        _, counts = move_channel_to_tenant(channel, target, drop_history=drop_history)
        for label, n in sorted(counts.items()):
            self.stdout.write(f"  moved {label}: {n}")
        self.stdout.write(self.style.SUCCESS("Done. The new owner must sign and scan QR again."))
