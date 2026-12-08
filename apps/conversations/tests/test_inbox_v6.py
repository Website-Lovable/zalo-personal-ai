"""V6.0 inbox: last-message preview, quick filters (?view=), owner-send context."""

import pytest
from django.utils import timezone

from apps.conversations.models import PendingOwnerSend
from tests.factories import ChannelFactory, ContactFactory, ConversationFactory, MessageFactory

pytestmark = pytest.mark.django_db


def _conv(tenant, name, **kw):
    channel = ChannelFactory(tenant=tenant)
    contact = ContactFactory(channel=channel, display_name=name)
    return ConversationFactory(contact=contact, last_message_at=timezone.now(), **kw)


def _by_name(resp):
    return {c["contact_name"]: c for c in resp.json()["results"]}


def test_list_has_last_message_preview(client_a, tenant_a):
    conv = _conv(tenant_a, "An")
    MessageFactory(conversation=conv, content="Cho hỏi giá")
    MessageFactory(
        conversation=conv, direction="outbound", content="Dạ em gửi ạ", is_ai_generated=True
    )
    empty = _conv(tenant_a, "Bình")
    rows = _by_name(client_a.get("/api/conversations/"))
    assert rows["An"]["last_message"] == {
        "text": "Dạ em gửi ạ",
        "direction": "outbound",
        "is_ai_generated": True,
        "message_type": "text",
    }
    assert rows["Bình"]["last_message"] is None
    # The detail view still works (no annotations needed there).
    assert client_a.get(f"/api/conversations/{empty.id}/").status_code == 200


def test_preview_is_cut_short(client_a, tenant_a):
    conv = _conv(tenant_a, "Dài")
    MessageFactory(conversation=conv, content="x" * 500)
    assert len(_by_name(client_a.get("/api/conversations/"))["Dài"]["last_message"]["text"]) == 160


@pytest.mark.parametrize(
    "view,expected",
    [
        ("unanswered", {"Chờ"}),
        ("hot", {"Nóng"}),
        ("takeover", {"Người"}),
        ("ai_off", {"Tắt"}),
        ("", {"Chờ", "Nóng", "Người", "Tắt", "Xong"}),
        ("nonsense", {"Chờ", "Nóng", "Người", "Tắt", "Xong"}),
    ],
)
def test_quick_filters(client_a, tenant_a, view, expected):
    waiting = _conv(tenant_a, "Chờ")
    MessageFactory(conversation=waiting, content="Alo?")
    done = _conv(tenant_a, "Xong")
    MessageFactory(conversation=done, content="Hỏi")
    MessageFactory(conversation=done, direction="outbound", content="Đáp", is_ai_generated=True)
    for name, field in (("Nóng", "is_hot_lead"), ("Người", "human_takeover")):
        c = _conv(tenant_a, name, **{field: True})
        MessageFactory(conversation=c, direction="outbound", content="ok")
    off = _conv(tenant_a, "Tắt", ai_enabled=False)
    MessageFactory(conversation=off, direction="outbound", content="ok")
    resp = client_a.get("/api/conversations/?view=" + view)
    assert set(_by_name(resp)) == expected


def test_mine_filter(client_a, owner_a, tenant_a):
    _conv(tenant_a, "Của tôi", assigned_to=owner_a)
    _conv(tenant_a, "Người khác")
    assert set(_by_name(client_a.get("/api/conversations/?view=mine"))) == {"Của tôi"}


def test_filters_never_cross_tenants(client_a, tenant_b):
    other = _conv(tenant_b, "Khách tenant B", is_hot_lead=True)
    MessageFactory(conversation=other, content="Alo")
    for view in ("", "hot", "unanswered"):
        assert client_a.get("/api/conversations/?view=" + view).json()["results"] == []


def test_owner_send_says_who_and_what_was_asked(client_a, tenant_a):
    conv = _conv(tenant_a, "Chị Hoa")
    asked = MessageFactory(conversation=conv, content="Học phí bao nhiêu?")
    PendingOwnerSend.objects.create(
        tenant=tenant_a,
        channel=conv.channel,
        conversation=conv,
        reply_to=asked,
        draft_text="Dạ ...",
    )
    PendingOwnerSend.objects.create(
        tenant=tenant_a, channel=conv.channel, conversation=conv, draft_text="Không trả lời tin nào"
    )
    rows = client_a.get("/api/owner-sends/?status=pending").json()["results"]
    by_draft = {r["draft_text"]: r for r in rows}
    assert by_draft["Dạ ..."]["contact_name"] == "Chị Hoa"
    assert by_draft["Dạ ..."]["customer_text"] == "Học phí bao nhiêu?"
    assert by_draft["Không trả lời tin nào"]["customer_text"] == ""
