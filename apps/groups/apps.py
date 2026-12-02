from django.apps import AppConfig


class GroupsConfig(AppConfig):
    name = "apps.groups"
    label = "zalo_groups"  # avoid confusion with django.contrib.auth's "Group" model
    verbose_name = "Nhóm Zalo"
