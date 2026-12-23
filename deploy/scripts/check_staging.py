"""Validate the effective staging Compose config before starting containers."""

import json
import sys
from urllib.parse import urlsplit

SAFE_SETTINGS = {
    "DJANGO_SETTINGS_MODULE": "config.settings.development",
    "DEBUG": "false",
    "LLM_PROVIDER": "mock",
    "ZALO_CHANNEL_BACKEND": "mock",
    "ZALO_PERSONAL_UNOFFICIAL_ENABLED": "false",
    "AIVA_INTEGRATION_MODE": "off",
    "CRS_INTEGRATION_ENABLED": "false",
    "BILLING_ENABLED": "false",
    "CLUSTER_ENABLED": "false",
    "AI_IMAGE_ENABLED": "false",
    "AI_MUSIC_ENABLED": "false",
    "AI_WEB_SEARCH_ENABLED": "false",
    "STT_BACKEND": "off",
    "EMAIL_HOST": "",
}
APP_ENV_KEYS = SAFE_SETTINGS.keys() | {
    "ALLOWED_HOSTS",
    "PUBLIC_BASE_URL",
    "DATABASE_URL",
    "REDIS_URL",
    "CACHE_BACKEND",
    "CHANNEL_LAYER",
    "CELERY_TASK_ALWAYS_EAGER",
    "SECRET_KEY",
    "JWT_SECRET_KEY",
    "ENCRYPTION_KEY",
    "ZALO_PERSONAL_SESSION_CHECK_SECONDS",
    "WEEKLY_VALUE_EMAIL_ENABLED",
}

DJANGO_SERVICES = {"web", "worker", "beat"}
SANDBOX_SERVICES = DJANGO_SERVICES | {"db", "redis"}


class UnsafeConfiguration(ValueError):
    """A staging config would violate the sandbox boundaries."""


def validate(config):
    services = config["services"]
    if config["name"] != "zalo-ai-staging" or set(services) != SANDBOX_SERVICES | {"sidecar"}:
        raise UnsafeConfiguration("unexpected staging project or services")

    network = config["networks"]["sandbox"]
    if not network.get("internal") or network.get("external"):
        raise UnsafeConfiguration("the sandbox network must be internal and project-owned")
    if config["volumes"]["staging-db"] != {"name": "zalo-ai-staging_staging-db"}:
        raise UnsafeConfiguration("the database volume must belong to the staging project")

    for name, service in services.items():
        expected_networks = {"sandbox"} if name in SANDBOX_SERVICES else set()
        expected_mode = "none" if name == "sidecar" else None
        if set(service.get("networks", {})) != expected_networks or (
            service.get("network_mode") != expected_mode
        ):
            raise UnsafeConfiguration(f"{name} has an unsafe network configuration")
        if any(
            service.get(key)
            for key in ("env_file", "privileged", "devices", "volumes_from", "secrets", "configs")
        ):
            raise UnsafeConfiguration(f"{name} has an unsafe container configuration")
        volume_sources = [
            (volume["type"], volume["source"], volume["target"])
            for volume in service.get("volumes", [])
        ]
        expected_volumes = (
            [("volume", "staging-db", "/var/lib/postgresql/data")] if name == "db" else []
        )
        if volume_sources != expected_volumes:
            raise UnsafeConfiguration(f"{name} has unexpected mounts")
        if service.get("ports"):
            raise UnsafeConfiguration(f"{name} has unexpected published ports")

    sidecar_env = services["sidecar"]["environment"]
    if sidecar_env.get("ZALO_PERSONAL_CLUSTER_STATUS_URL") != "http://127.0.0.1:3100/healthz":
        raise UnsafeConfiguration("the Sidecar must stay fenced on standby")

    for name in DJANGO_SERVICES:
        environment = services[name]["environment"]
        allowed_keys = APP_ENV_KEYS | {"STAGING_DEMO_PASSWORD"} if name == "web" else APP_ENV_KEYS
        if environment.keys() - allowed_keys:
            raise UnsafeConfiguration(f"{name} has unexpected environment variables")
        for key, expected in SAFE_SETTINGS.items():
            if environment.get(key) != expected:
                raise UnsafeConfiguration(f"{name}: unsafe {key} setting")
        database = urlsplit(environment["DATABASE_URL"])
        endpoint = (database.scheme, database.hostname, database.port, database.path)
        if endpoint != ("postgres", "db", 5432, "/staging") or database.username != "staging":
            raise UnsafeConfiguration(f"{name}: database must be the staging service")
        if database.query:
            raise UnsafeConfiguration(f"{name}: unexpected database connection options")
        if environment.get("REDIS_URL") != "redis://redis:6379/0":
            raise UnsafeConfiguration(f"{name}: Redis must be the staging service")


if __name__ == "__main__":
    try:
        validate(json.load(sys.stdin))
    except UnsafeConfiguration as exc:
        sys.exit(f"Staging preflight failed: {exc}")
    except (KeyError, TypeError, ValueError):
        sys.exit("Staging preflight failed: invalid Compose config")
    print("Staging preflight passed")
