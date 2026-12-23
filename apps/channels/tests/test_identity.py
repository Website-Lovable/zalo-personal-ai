import pytest

from apps.channels.identity import channel_identity, mask_phone, normalize_phone
from tests.factories import ChannelFactory

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("raw", "masked"),
    [("0983581369", "0983 *** 369"), ("+84 983 581 369", "0983 *** 369"), ("abc", ""), ("", "")],
)
def test_mask_phone(raw, masked):
    assert mask_phone(raw) == masked


def test_normalize_phone_rejects_short_numbers():
    assert normalize_phone("12345") == ""


def test_identity_roles(tenant_a):
    admin = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal", name="Chính")
    assistant = ChannelFactory(
        tenant=tenant_a,
        channel_type="zalo_personal",
        name="Trợ lý",
        config={"speak_as": "consultant", "zalo_display_name": "Tro Ly Sonai"},
    )
    oa = ChannelFactory(tenant=tenant_a, channel_type="zalo_oa")
    assert channel_identity(admin)["role_label"] == "Nick quản trị"
    info = channel_identity(assistant)
    assert info["role_label"] == "Nick trợ lý (khách)" and info["nick_name"] == "Tro Ly Sonai"
    assert channel_identity(oa)["role"] == ""


def test_phone_is_saved_and_only_masked_is_exposed(client_a, tenant_a):
    ch = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal")
    resp = client_a.patch(
        f"/api/channels/{ch.pk}/persona/", {"account_phone": "0983581369"}, format="json"
    )
    assert resp.status_code == 200
    assert resp.json()["identity"]["phone_masked"] == "0983 *** 369"
    body = client_a.get(f"/api/channels/{ch.pk}/").json()
    assert body["identity"]["phone_masked"] == "0983 *** 369"
    assert "0983581369" not in str(body)
    bad = client_a.patch(f"/api/channels/{ch.pk}/persona/", {"account_phone": "12"}, format="json")
    assert bad.status_code == 400


def test_identity_does_not_leak_across_tenants(client_b, tenant_a):
    ch = ChannelFactory(tenant=tenant_a, channel_type="zalo_personal")
    assert (
        client_b.patch(
            f"/api/channels/{ch.pk}/persona/", {"account_phone": "0983581369"}, format="json"
        ).status_code
        == 404
    )
