from django.apps import AppConfig


class GiftsConfig(AppConfig):
    name = "apps.gifts"
    label = "gifts"
    verbose_name = "Kho quà chăm sóc nhóm"

    def ready(self):
        from . import signals  # noqa: F401
