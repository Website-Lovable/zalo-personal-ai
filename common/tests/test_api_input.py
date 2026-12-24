"""Malformed input answers 400, never 500 (pre-launch test round, 24/12/2026)."""

import pytest
from rest_framework.test import APIClient

from conftest import auth_client
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db

BODIES = ["[]", '"x"', "1", "null", "true", "[1, 2]"]


@pytest.mark.parametrize("body", BODIES)
@pytest.mark.parametrize(
    "method,url",
    [
        ("post", "/api/auth/password-reset/"),
        ("post", "/api/auth/register/resend/"),
        ("post", "/api/auth/login/"),
    ],
)
def test_public_endpoints_refuse_a_body_that_is_not_an_object(method, url, body):
    r = getattr(APIClient(), method)(url, body, content_type="application/json")
    assert r.status_code == 400


@pytest.mark.parametrize("body", BODIES)
@pytest.mark.parametrize(
    "method,url",
    [
        ("patch", "/api/dashboard/preferences/"),
        ("patch", "/api/dashboard/value/"),
        ("patch", "/api/kpi/"),
        ("post", "/api/gifts/programme/"),
        ("post", "/api/operator/tenants/"),
        ("patch", "/api/operator/tenants/1/"),
    ],
)
def test_private_endpoints_refuse_a_body_that_is_not_an_object(tenant_a, method, url, body):
    client = auth_client(UserFactory(tenant=tenant_a, role="owner", is_staff=True))
    assert getattr(client, method)(url, body, content_type="application/json").status_code == 400


@pytest.mark.parametrize(
    "query,status",
    [
        ("offset=abc", 400),
        ("page_size=1.5", 400),
        ("offset=-5", 200),
        ("page_size=-1", 200),
        ("offset=99999999999999999999", 200),
        ("q=%00", 400),
    ],
)
@pytest.mark.parametrize(
    "url", ["/api/audit-log/", "/api/operator/tenants/", "/api/operator/payments/"]
)
def test_paging_parameters_never_crash(tenant_a, url, query, status):
    client = auth_client(UserFactory(tenant=tenant_a, role="owner", is_staff=True))
    assert client.get(f"{url}?{query}").status_code == status


@pytest.mark.parametrize("kind", ["images", "songs"])
def test_library_file_with_a_bad_id_is_not_found(client_a, kind):
    assert client_a.get(f"/api/library/{kind}/abc/file/").status_code == 404
