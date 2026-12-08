"""Record a platform job's last run for the health page, e.g. after a manual backup:

python manage.py ops_beat backup --detail file=backup_before_x.sql --detail where=Drive
python manage.py ops_beat backup --failed --detail error="pg_dump failed"
"""

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.ops.models import SystemHeartbeat


class Command(BaseCommand):
    help = "Record the last run of a platform job (backup, deploy) for Sức khỏe hệ thống."

    def add_arguments(self, parser):
        parser.add_argument("name", choices=["backup", "deploy"])
        parser.add_argument("--failed", action="store_true")
        parser.add_argument("--detail", action="append", default=[], metavar="KEY=VALUE")

    def handle(self, *args, name, failed, detail, **options):
        data = {}
        for item in detail:
            if "=" not in item:
                raise CommandError(f"--detail needs KEY=VALUE, got {item!r}")
            key, value = item.split("=", 1)
            data[key.strip()[:40]] = value.strip()[:300]
        SystemHeartbeat.objects.update_or_create(
            name=name, defaults={"at": timezone.now(), "ok": not failed, "detail": data}
        )
        self.stdout.write(f"{name}: {'failed' if failed else 'ok'} {data}")
