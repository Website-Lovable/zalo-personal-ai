"""After an operator hard-deletes a tenant its people can sign up again (02/12 report)."""

import pytest
from django.test import override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import Tenant, User
from apps.accounts.signup import make_verify_token
from conftest import auth_client
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db

SIGNUP = {
    "tenant_name": "Học vện Aiva",
    "username": "Phuongdongaiva",
    "email": "phuong@example.com",
    "password": "S3cure-pass-99",
    "phone": "0901234567",
    "accept_terms": True,
}


@pytest.fixture
def operator(tenant_a):
    return UserFactory(tenant=tenant_a, role="owner", is_staff=True)


def _signup():
    return APIClient().post("/api/auth/register/", SIGNUP, format="json")


def _delete(operator, tenant):
    res = auth_client(operator).delete(
        f"/api/operator/tenants/{tenant.pk}/", {"confirm_name": tenant.name}, format="json"
    )
    assert res.status_code == 204


@override_settings(SELF_SIGNUP_ENABLED=True, SIGNUP_EMAIL_VERIFICATION=True)
def test_same_username_email_and_name_can_register_again(operator):
    assert _signup().status_code == 201
    tenant = Tenant.objects.get(name=SIGNUP["tenant_name"])
    _delete(operator, tenant)
    assert not User.objects.filter(username=SIGNUP["username"]).exists()

    res = _signup()
    assert res.status_code == 201, res.data
    again = Tenant.objects.get(name=SIGNUP["tenant_name"])
    assert again.pk != tenant.pk
    assert again.slug == tenant.slug  # freed slug is reused


@override_settings(SELF_SIGNUP_ENABLED=True, SIGNUP_EMAIL_VERIFICATION=True)
def test_old_activation_link_says_account_was_deleted(operator):
    _signup()
    user = User.objects.get(username=SIGNUP["username"])
    token = make_verify_token(user)
    _delete(operator, user.tenant)

    res = APIClient().post("/api/auth/register/verify/", {"token": token}, format="json")
    assert res.status_code == 400
    assert res.data["code"] == "deleted"
    assert "đăng ký lại" in res.data["detail"]


@override_settings(SELF_SIGNUP_ENABLED=True, SIGNUP_EMAIL_VERIFICATION=False)
def test_open_browser_of_deleted_user_gets_401_not_500(operator):
    _signup()
    user = User.objects.get(username=SIGNUP["username"])
    access = str(RefreshToken.for_user(user).access_token)
    _delete(operator, user.tenant)

    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    for path in ("/api/dashboard/stats/", "/api/contacts/", "/api/auth/me/"):
        assert client.get(path).status_code == 401, path


@override_settings(ZALO_PERSONAL_UNOFFICIAL_ENABLED=True)
def test_delete_stops_sidecar_session_of_channel_mid_qr_login(operator, tenant_b):
    from apps.channels.models import Channel
    from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter
    from tests.factories import ChannelFactory

    FakePersonalAdapter.reset()
    tenant_b.name = "Học Viện Ai"
    tenant_b.save()
    channel = ChannelFactory(
        tenant=tenant_b,
        channel_type="zalo_personal",
        status=Channel.Status.DISCONNECTED,
        session_data="",  # QR shown, login not finished
    )
    FakePersonalAdapter.live.add(channel.pk)
    _delete(operator, tenant_b)
    assert channel.pk not in FakePersonalAdapter.live
    FakePersonalAdapter.reset()
