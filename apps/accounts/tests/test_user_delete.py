"""Owner deletes staff accounts; the owner account and yourself are protected."""

import pytest

from apps.accounts.models import Tenant, User
from common.models import AuditLog
from conftest import auth_client
from tests.factories import ConversationFactory, UserFactory

pytestmark = pytest.mark.django_db


def test_owner_deletes_staff_and_keeps_history(client_a, tenant_a):
    staff = UserFactory(tenant=tenant_a, role="staff", username="info.vgic.vn")
    conversation = ConversationFactory(contact__channel__tenant=tenant_a, tenant=tenant_a)
    conversation.assigned_to = staff
    conversation.save()

    assert client_a.delete(f"/api/users/{staff.pk}/").status_code == 204

    assert not User.objects.filter(pk=staff.pk).exists()
    conversation.refresh_from_db()
    assert conversation.assigned_to_id is None  # conversation kept, just unassigned
    entry = AuditLog.objects.get(action="user.deleted", object_id=str(staff.pk))
    assert entry.changes["username"] == "info.vgic.vn"
    assert client_a.get("/api/plan/").json()["usage"]["users"] == 1


def test_deleted_staff_cannot_use_old_token(tenant_a, client_a):
    staff = UserFactory(tenant=tenant_a, role="staff")
    staff_client = auth_client(staff)
    assert staff_client.get("/api/auth/me/").status_code == 200
    assert client_a.delete(f"/api/users/{staff.pk}/").status_code == 204
    assert staff_client.get("/api/auth/me/").status_code == 401


def test_owner_cannot_delete_self(client_a, owner_a):
    response = client_a.delete(f"/api/users/{owner_a.pk}/")
    assert response.status_code == 400
    assert User.objects.filter(pk=owner_a.pk).exists()


def test_owner_cannot_delete_another_owner(client_a, tenant_a):
    other_owner = UserFactory(tenant=tenant_a, role="owner")
    assert client_a.delete(f"/api/users/{other_owner.pk}/").status_code == 400
    assert User.objects.filter(pk=other_owner.pk).exists()


@pytest.mark.parametrize("role", ["admin", "team_lead", "staff", "viewer"])
def test_only_owner_can_delete_users(tenant_a, role):
    actor = UserFactory(tenant=tenant_a, role=role)
    target = UserFactory(tenant=tenant_a, role="staff")
    assert auth_client(actor).delete(f"/api/users/{target.pk}/").status_code == 403
    assert User.objects.filter(pk=target.pk).exists()


def test_owner_cannot_delete_user_of_other_tenant(client_a, tenant_b):
    stranger = UserFactory(tenant=tenant_b, role="staff")
    assert client_a.delete(f"/api/users/{stranger.pk}/").status_code == 404
    assert User.objects.filter(pk=stranger.pk).exists()


def test_tenant_cannot_be_deleted_through_api(client_a, tenant_a):
    assert client_a.delete("/api/tenant/").status_code == 405
    assert Tenant.objects.filter(pk=tenant_a.pk).exists()
