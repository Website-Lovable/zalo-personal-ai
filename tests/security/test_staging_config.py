"""Keep the staging preflight fail-closed when the Compose topology changes."""

import pytest

from deploy.scripts.check_staging import SAFE_SETTINGS, UnsafeConfiguration, validate


@pytest.fixture
def staging_config():
    services = {"db": {"networks": {"sandbox": {}}}, "redis": {"networks": {"sandbox": {}}}}
    services["db"]["volumes"] = [
        {"type": "volume", "source": "staging-db", "target": "/var/lib/postgresql/data"}
    ]
    services["sidecar"] = {
        "network_mode": "none",
        "environment": {"ZALO_PERSONAL_CLUSTER_STATUS_URL": "http://127.0.0.1:3100/healthz"},
    }
    for name in ("web", "worker", "beat"):
        services[name] = {
            "networks": {"sandbox": {}},
            "environment": {
                **SAFE_SETTINGS,
                "DATABASE_URL": "postgres://staging@db:5432/staging",
                "REDIS_URL": "redis://redis:6379/0",
            },
        }
    return {
        "name": "zalo-ai-staging",
        "services": services,
        "networks": {"sandbox": {"internal": True}},
        "volumes": {"staging-db": {"name": "zalo-ai-staging_staging-db"}},
    }


def test_preflight_accepts_isolated_staging(staging_config):
    validate(staging_config)


@pytest.mark.parametrize(
    ("name", "key", "value", "error"),
    [
        ("worker", "ZALO_CHANNEL_BACKEND", "real", "unsafe ZALO_CHANNEL_BACKEND"),
        ("web", "LLM_PROVIDER", "anthropic", "unsafe LLM_PROVIDER"),
        ("web", "ANTHROPIC_API_KEY", "synthetic", "unexpected environment variables"),
        ("beat", "DATABASE_URL", "postgres://staging@db.example.invalid:5432/staging", "database"),
        ("beat", "REDIS_URL", "redis://db.example.invalid:6379/0", "Redis"),
        ("sidecar", "ZALO_PERSONAL_CLUSTER_STATUS_URL", "", "fenced on standby"),
    ],
)
def test_preflight_rejects_unsafe_environment(staging_config, name, key, value, error):
    staging_config["services"][name]["environment"][key] = value
    with pytest.raises(UnsafeConfiguration, match=error):
        validate(staging_config)


def test_preflight_rejects_outbound_network(staging_config):
    staging_config["networks"]["sandbox"]["internal"] = False
    with pytest.raises(UnsafeConfiguration, match="network must be internal"):
        validate(staging_config)


def test_preflight_rejects_published_database(staging_config):
    staging_config["services"]["db"]["ports"] = [{"published": "5432", "target": 5432}]
    with pytest.raises(UnsafeConfiguration, match="unexpected published ports"):
        validate(staging_config)
