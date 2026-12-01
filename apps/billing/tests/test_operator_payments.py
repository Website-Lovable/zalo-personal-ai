"""Operator Console › Thanh toán: read-only list of every tenant's payment orders."""

import pytest
from django.utils import timezone

from apps.billing.models import PaymentOrder
from conftest import auth_client
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db
URL = "/api/operator/payments/"


def _order(tenant, code, status="pending", sandbox=True, amount=500_000, **kw):
    return PaymentOrder.objects.create(
        tenant=tenant,
        order_code=code,
        tier="pro",
        amount_vnd=amount,
        status=status,
        sandbox=sandbox,
        raw_response={"vpc_SecureHash": "SECRET-HASH", "vpc_CardNum": "411111xxxxxx1111"},
        **kw,
    )


@pytest.fixture
def operator(db):
    return auth_client(UserFactory(tenant=None, is_staff=True))


def test_lists_orders_of_all_tenants(operator, tenant_a, tenant_b, owner_a):
    _order(tenant_a, "ZA1", created_by=owner_a)
    end = timezone.now() + timezone.timedelta(days=30)
    _order(
        tenant_b,
        "ZB1",
        status="paid",
        sandbox=False,
        amount=1_200_000,
        provider_txn_no="TXN-9",
        period_end=end,
        paid_at=timezone.now(),
    )
    data = operator.get(URL).json()
    assert data["count"] == 2
    rows = {r["order_code"]: r for r in data["results"]}
    assert (
        rows["ZA1"]["tenant_name"] == tenant_a.name
        and rows["ZA1"]["created_by"] == owner_a.username
    )
    assert rows["ZB1"]["provider_txn_no"] == "TXN-9" and rows["ZB1"]["period_end"]
    assert data["summary"] == {"total": 2, "paid": 1, "pending": 1, "paid_live_vnd": 1_200_000}


def test_never_exposes_raw_response_or_card(operator, tenant_a):
    _order(tenant_a, "ZA1")
    body = operator.get(URL).content.decode()
    assert "raw_response" not in body and "SECRET-HASH" not in body and "411111" not in body


def test_filters(operator, tenant_a, tenant_b):
    _order(tenant_a, "ZA1")
    _order(tenant_b, "ZB1", status="paid", provider_txn_no="TXN-77")
    assert [r["order_code"] for r in operator.get(URL + "?status=paid").json()["results"]] == [
        "ZB1"
    ]
    assert [r["order_code"] for r in operator.get(URL + "?q=TXN-77").json()["results"]] == ["ZB1"]
    assert operator.get(URL + "?q=" + tenant_a.name).json()["count"] == 1
    assert operator.get(URL + "?status=bogus").status_code == 400
    assert operator.get(URL + "?page_size=x").status_code == 400
    assert len(operator.get(URL + "?page_size=1&offset=1").json()["results"]) == 1


def test_read_only(operator, tenant_a):
    _order(tenant_a, "ZA1")
    for method in ("post", "put", "patch", "delete"):
        assert getattr(operator, method)(URL, {"status": "paid"}, format="json").status_code == 405
    assert PaymentOrder.objects.get(order_code="ZA1").status == "pending"


def test_staff_only(client_a, tenant_a):
    _order(tenant_a, "ZA1")
    assert client_a.get(URL).status_code == 403
    assert auth_client(UserFactory(tenant=tenant_a, role="owner")).get(URL).status_code == 403
