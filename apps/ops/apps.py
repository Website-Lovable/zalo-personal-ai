from django.apps import AppConfig


class OpsConfig(AppConfig):
    name = "apps.ops"
    label = "ops"
    verbose_name = "Sức khỏe hệ thống và cảnh báo"

    def ready(self):
        from . import receivers

        receivers.connect()
