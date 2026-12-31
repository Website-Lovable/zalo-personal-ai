from django.apps import AppConfig


class CRSIntegrationConfig(AppConfig):
    name = "apps.integrations.crs"
    label = "crs"
    verbose_name = "Gửi lead sang CRS"

    def ready(self):
        from . import signals  # noqa: F401 - connects the phone-number safety net
