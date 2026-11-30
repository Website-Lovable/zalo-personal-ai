from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Fix son_owner role to owner + is_staff=True"

    def handle(self, *args, **kwargs):
        from apps.accounts.models import User

        try:
            u = User.objects.get(username="son_owner")
            u.role = "owner"
            u.is_staff = True
            u.is_superuser = True
            u.save()
            msg = f"Fixed: {u.username} role={u.role} is_staff={u.is_staff}"
            self.stdout.write(self.style.SUCCESS(msg))
        except User.DoesNotExist:
            self.stdout.write(self.style.ERROR("son_owner not found"))
