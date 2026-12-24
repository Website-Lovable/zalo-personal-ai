"""Operator console: "Xem với tư cách khách" — read-only look at one customer's UI.

Covers the three promises made to the tenant: only platform staff can start one, it cannot
write anything (no Zalo message, no setting change, no delete, no payment), and both entering
and leaving are written to the audit log.
"""

import pytest
from rest_framework.test import APIClient

from apps.accounts.impersonation import ACTOR_CLAIM
from apps.accounts.models import Tenant, User
from common.models import AuditLog
from conftest import auth_client
from tests.factories import ContactFactory, UserFactory

pytestmark = pytest.mark.django_db

IMPERSONATE = "/api/operator/tenants/{}/impersonate/"
EXIT = "/api/operator/impersonate/exit/"


@pytest.fixture
def operator(tenant_a):
    """Platform staff: owner of the operator's own tenant, with Django staff rights."""
    return UserFactory(tenant=tenant_a, role="owner", is_staff=True)


@pytest.fixture
def customer(tenant_b, owner_b):
    tenant_b.name = "Khách thật"
    tenant_b.save()
    return tenant_b


def imp_client(token: str) -> APIClient:
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def start(operator, tenant):
    res = auth_client(operator).post(IMPERSONATE.format(tenant.pk))
    assert res.status_code == 200, res.data
    return res.data


def test_staff_gets_a_read_only_token_for_the_tenant_owner(operator, customer, owner_b):
    data = start(operator, customer)

    assert data["tenant_name"] == "Khách thật"
    assert data["username"] == owner_b.username
    assert data["read_only"] is True

    me = imp_client(data["access"]).get("/api/auth/me/")
    assert me.status_code == 200
    assert me.data["username"] == owner_b.username
    assert me.data["impersonation"] == {
        "active": True,
        "by_username": operator.username,
        "tenant_name": "Khách thật",
        "read_only": True,
    }
    # The customer's data is readable: this is the point of the feature.
    assert imp_client(data["access"]).get("/api/tenant/").data["name"] == "Khách thật"


def test_ordinary_users_and_other_tenants_cannot_start_one(owner_a, owner_b, customer, tenant_a):
    """Neither the customer's own owner nor another tenant's owner may call the endpoint."""
    for user in (owner_a, owner_b):
        res = auth_client(user).post(IMPERSONATE.format(customer.pk))
        assert res.status_code == 403, (user.username, res.status_code)
    # Not even an admin of the operator's own tenant: platform staff only.
    tenant_admin = UserFactory(tenant=tenant_a, role="admin")
    res = auth_client(tenant_admin).post(IMPERSONATE.format(customer.pk))
    assert res.status_code == 403
    # And not without logging in at all.
    assert APIClient().post(IMPERSONATE.format(customer.pk)).status_code == 401
    assert not AuditLog.objects.filter(action="operator.impersonation_started").exists()


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        # Sending a message to a Zalo contact (the dangerous one: it leaves the system)
        ("post", "/api/conversations/{conversation}/reply/", {"body": "xin chào"}),
        # Changing what the AI does / the tenant's settings
        ("patch", "/api/tenant/", {"name": "Tên mới"}),
        ("post", "/api/ai/emergency-stop/", {"reason": "x"}),
        # Destroying data
        ("delete", "/api/contacts/{contact}/", None),
        # Paying / changing the plan
        ("post", "/api/plan/upgrade-request/", {"tier": "pro"}),
        ("post", "/api/billing/checkout/", {"tier": "pro"}),
        # Even the live-notification ticket (a POST) is refused: read-only means read-only.
        ("post", "/api/notifications/ticket/", None),
    ],
)
def test_every_write_is_refused_in_this_mode(operator, customer, owner_b, method, path, body):
    from tests.factories import ChannelFactory, ConversationFactory

    contact = ContactFactory(channel=ChannelFactory(tenant=customer), tenant=customer)
    conversation = ConversationFactory(contact=contact, tenant=customer)
    url = path.format(contact=contact.pk, conversation=conversation.pk)

    client = imp_client(start(operator, customer)["access"])
    res = getattr(client, method)(url, body, format="json")

    assert res.status_code == 403, (url, res.status_code)
    # Refused by the middleware, so it is a plain JsonResponse, not a DRF one.
    assert "chỉ đọc" in res.json()["detail"].lower()
    # Nothing changed.
    customer.refresh_from_db()
    assert customer.name == "Khách thật"
    assert User.objects.filter(pk=owner_b.pk).exists()


def test_both_entering_and_leaving_are_logged(operator, customer, owner_b):
    """Logged on the operator's own tenant, so the customer does not see it in their Nhật ký."""
    data = start(operator, customer)

    entry = AuditLog.objects.get(action="operator.impersonation_started")
    assert entry.tenant_id == operator.tenant_id
    assert entry.user_id == operator.pk
    assert entry.changes["tenant_id"] == customer.pk
    assert entry.changes["tenant_name"] == customer.name
    assert entry.changes["as_user"] == owner_b.username

    assert imp_client(data["access"]).post(EXIT).status_code == 204

    left = AuditLog.objects.get(action="operator.impersonation_ended")
    assert left.tenant_id == operator.tenant_id
    assert left.user_id == operator.pk  # who looked, not the customer whose account was used
    assert left.changes["tenant_name"] == customer.name
    assert left.changes["as_user"] == owner_b.username


def test_the_customer_never_sees_the_look_in_their_own_audit_log(operator, customer, owner_b):
    """Anh Sơn asked that this stay hidden from the customer: their Nhật ký shows nothing."""
    data = start(operator, customer)
    assert imp_client(data["access"]).post(EXIT).status_code == 204

    assert not AuditLog.objects.filter(
        tenant=customer, action__startswith="operator.impersonation"
    ).exists()
    rows = auth_client(owner_b).get("/api/audit-log/").data["results"]
    assert not [r for r in rows if "impersonation" in r["action"]]


def test_exit_needs_an_impersonation_token(owner_b, operator):
    """A normal session cannot fake a "left the customer's UI" entry."""
    res = auth_client(owner_b).post(EXIT)
    assert res.status_code == 400
    assert not AuditLog.objects.filter(action="operator.impersonation_ended").exists()


def test_the_token_cannot_reach_the_operator_console(operator, customer):
    """The customer's token is a customer's token: the platform area stays closed."""
    client = imp_client(start(operator, customer)["access"])
    assert client.get("/api/operator/tenants/").status_code == 403
    assert client.post(IMPERSONATE.format(customer.pk)).status_code == 403


def test_refuses_platform_admins_own_tenant_and_disabled_tenants(operator, tenant_a, customer):
    client = auth_client(operator)
    # Your own tenant / any tenant holding a platform admin account: no.
    assert client.post(IMPERSONATE.format(tenant_a.pk)).status_code == 400
    other_staff_tenant = Tenant.objects.create(name="Nền tảng 2", slug="nen-tang-2")
    UserFactory(tenant=other_staff_tenant, role="owner", is_staff=True)
    assert client.post(IMPERSONATE.format(other_staff_tenant.pk)).status_code == 400
    # A disabled tenant would answer 403 on every call, so say so instead.
    customer.is_active = False
    customer.save(update_fields=["is_active"])
    res = client.post(IMPERSONATE.format(customer.pk))
    assert res.status_code == 400
    assert "vô hiệu hóa" in str(res.data["detail"]).lower()
    assert client.post(IMPERSONATE.format(9_999_999)).status_code == 404


def test_tenant_without_an_active_owner_is_refused(operator, tenant_b, owner_b):
    owner_b.is_active = False
    owner_b.save(update_fields=["is_active"])
    res = auth_client(operator).post(IMPERSONATE.format(tenant_b.pk))
    assert res.status_code == 400
    assert "tài khoản chủ" in str(res.data["detail"]).lower()


def test_the_token_carries_the_actor_and_no_refresh_token_is_issued(operator, customer):
    from rest_framework_simplejwt.tokens import AccessToken

    data = start(operator, customer)
    assert "refresh" not in data
    token = AccessToken(data["access"])
    assert token[ACTOR_CLAIM] == operator.pk
    # Short-lived: a look, not a second login.
    assert token.payload["exp"] - token.payload["iat"] <= 30 * 60
