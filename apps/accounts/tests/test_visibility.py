"""Members of one tenant only read the conversations they were given.

Two channels, one customer each. The staff member is granted channel "mine"; every endpoint
that returns customer data must behave as if the other channel's customer did not exist.
"""

import pytest
from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import ChannelMember
from apps.accounts.visibility import RULES, can_see, visible_to
from apps.ai_engine.models import AIReplyLog
from apps.channels.models import Channel
from apps.conversations.models import Conversation, ConversationNote, PendingOwnerSend
from apps.dashboard.notifications import make_ticket, notify
from apps.design.models import DesignImage
from apps.gifts.models import GiftItem, GiftRequest
from apps.groups.models import GroupMessage, GroupReplyDraft, ZaloGroup
from apps.integrations.crs.models import CRSLead
from apps.music.models import Song
from apps.ops.models import UrgentAlert
from common.models import AuditLog
from config.asgi import application
from conftest import auth_client
from tests.factories import (
    ApprovalFactory,
    ChannelFactory,
    ContactFactory,
    ContactGroupFactory,
    ConversationFactory,
    LongTermMemoryFactory,
    MessageFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db

RESTRICTED = ["viewer", "staff", "team_lead"]
LISTS = [
    "conversations",
    "contacts",
    "approvals",
    "owner-sends",
    "memories",
    "ai/runs",
    "leads",
    "library/images",
    "library/songs",
    "groups",
    "group-drafts",
]


def _customer(tenant, name):
    """One customer on a new channel, with a row in every list."""
    channel = ChannelFactory(tenant=tenant, name=f"Kênh {name}", status="active")
    contact = ContactFactory(channel=channel, display_name=f"Khách {name}")
    conversation = ConversationFactory(contact=contact)
    message = MessageFactory(conversation=conversation, content=f"bimat {name}")
    common = {"tenant": tenant, "conversation": conversation}
    group = ZaloGroup.objects.create(
        tenant=tenant, channel=channel, zalo_group_id=f"g-{name}", name=f"Nhóm bimat {name}"
    )
    trigger = GroupMessage.objects.create(
        tenant=tenant, group=group, direction="inbound", idempotency_key=f"gm-{name}"
    )
    approval = ApprovalFactory(conversation=conversation, contact=contact, message=message)
    UrgentAlert.objects.create(
        tenant=tenant, kind="hot_lead", key=f"conv:{conversation.pk}", title=f"Nóng {name}"
    )
    UrgentAlert.objects.create(
        tenant=tenant, kind="human_needed", key=f"approval:{approval.pk}", title=f"Cần {name}"
    )
    return {
        "channel": channel,
        "contact": contact,
        "message": message,
        "conversations": conversation,
        "contacts": contact,
        "approvals": approval,
        "owner-sends": PendingOwnerSend.objects.create(channel=channel, **common),
        "memories": LongTermMemoryFactory(contact=contact),
        "ai/runs": AIReplyLog.objects.create(
            inbound_message=message, output_message=message, outcome="sent", **common
        ),
        "leads": CRSLead.objects.create(
            contact=contact,
            channel=channel,
            phone="0912345678",
            full_name=name,
            captured_at=timezone.now(),
            **common,
        ),
        "library/images": DesignImage.objects.create(image=b"jpg", **common),
        "library/songs": Song.objects.create(audio=b"mp3", **common),
        "groups": group,
        "group-drafts": GroupReplyDraft.objects.create(
            tenant=tenant, group=group, trigger_message=trigger, draft_text=f"bimat {name}"
        ),
    }


@pytest.fixture
def mine(tenant_a):
    return _customer(tenant_a, "Lan")


@pytest.fixture
def other(tenant_a):
    return _customer(tenant_a, "Hoa")


def _member(tenant, role="staff", channel=None, **kwargs):
    user = UserFactory(tenant=tenant, role=role, **kwargs)
    if channel:
        ChannelMember.objects.create(user=user, channel=channel)
    return user


def _ids(client, endpoint):
    response = client.get(f"/api/{endpoint}/")
    assert response.status_code == 200, (endpoint, response.content[:200])
    return {row["id"] for row in response.json()["results"]}


@pytest.mark.parametrize("role", RESTRICTED)
@pytest.mark.parametrize("endpoint", LISTS)
def test_restricted_roles_read_only_their_channels(tenant_a, mine, other, role, endpoint):
    client = auth_client(_member(tenant_a, role, mine["channel"]))
    if endpoint == "leads" and role == "viewer":
        assert client.get("/api/leads/").status_code == 403  # phone numbers: staff and above
        return
    assert _ids(client, endpoint) == {mine[endpoint].pk}
    assert client.get(f"/api/{endpoint}/{mine[endpoint].pk}/").status_code == 200
    assert client.get(f"/api/{endpoint}/{other[endpoint].pk}/").status_code == 404


@pytest.mark.parametrize("role", ["owner", "admin"])
@pytest.mark.parametrize("endpoint", LISTS)
def test_owner_and_admin_read_everything(tenant_a, mine, other, role, endpoint):
    client = auth_client(_member(tenant_a, role))
    assert _ids(client, endpoint) == {mine[endpoint].pk, other[endpoint].pk}


@pytest.mark.parametrize("endpoint", LISTS)
def test_without_any_grant_nothing_is_visible(tenant_a, mine, endpoint):
    assert _ids(auth_client(_member(tenant_a)), endpoint) == set()


def test_sub_resources_of_a_hidden_customer_are_404(tenant_a, mine, other, owner_a):
    staff = _member(tenant_a, channel=mine["channel"])
    client = auth_client(staff)
    for data, status in ((mine, 200), (other, 404)):
        conversation, contact = data["conversations"], data["contact"]
        for url in (
            f"/api/conversations/{conversation.pk}/messages/",
            f"/api/conversations/{conversation.pk}/notes/",
            f"/api/contacts/{contact.pk}/memory/",
            f"/api/library/images/{data['library/images'].pk}/file/",
            f"/api/library/songs/{data['library/songs'].pk}/file/",
            f"/api/groups/{data['groups'].pk}/messages/",
            f"/api/ai/runs/why/?message={data['message'].pk}",
        ):
            assert client.get(url).status_code == status, url
    hidden = other["conversations"]
    url = f"/api/conversations/{hidden.pk}/notes/"
    note = ConversationNote.objects.create(
        tenant=tenant_a, conversation=hidden, author=staff, body="cũ"
    )
    assert client.delete(f"{url}{note.pk}/").status_code == 404
    draft = other["group-drafts"]
    # Acting on a group draft starts at team lead; a lead of another channel cannot see it.
    assert client.post(f"/api/group-drafts/{draft.pk}/reject/").status_code == 403
    lead = auth_client(_member(tenant_a, "team_lead", mine["channel"]))
    assert lead.post(f"/api/group-drafts/{draft.pk}/reject/").status_code == 404
    assert lead.post(f"/api/group-drafts/{draft.pk}/send/", {"text": "x"}).status_code == 404


def test_search_counts_and_group_members_hide_the_other_channel(tenant_a, mine, other):
    lead = _member(tenant_a, "team_lead", mine["channel"])
    client = auth_client(lead)
    found = client.get("/api/search/?q=bimat").json()
    assert [m["conversation"] for m in found["messages"]] == [mine["conversations"].pk]
    assert [g["id"] for g in found["groups"]] == [mine["groups"].pk]
    found = client.get("/api/search/?q=Khách").json()
    assert [c["id"] for c in found["contacts"]] == [mine["contact"].pk]
    found = client.get("/api/search/?q=0912345678").json()
    assert [row["id"] for row in found["leads"]] == [mine["leads"].pk]

    assert client.get("/api/leads/counts/").json()["all"] == 1
    assert client.get("/api/group-drafts/counts/").json()["pending"] == 1
    stats = client.get("/api/dashboard/stats/").json()
    assert stats["conversations"] == stats["contacts"] == stats["pending_approvals"] == 1
    assert stats["pending_group_drafts"] == 1 and stats["channels"] == 2

    group = ContactGroupFactory(tenant=tenant_a)
    group.contacts.add(mine["contact"], other["contact"])
    members = client.get(f"/api/contact-groups/{group.pk}/members/").json()["results"]
    assert [c["id"] for c in members] == [mine["contact"].pk]


def test_gift_requests_name_only_members_of_granted_channels(tenant_a, mine, other, owner_a):
    gift = GiftItem.objects.create(tenant=tenant_a, code="#T-1", title="Quà thử")
    for row, member in ((mine, "Người xin Lan"), (other, "Người xin Hoa")):
        GiftRequest.objects.create(
            tenant=tenant_a, group=row["groups"], gift=gift, zalo_uid=member, member_name=member
        )
    names = lambda user: {  # noqa: E731
        r["member_name"] for r in auth_client(user).get("/api/gifts/programme/").json()["requests"]
    }
    assert names(_member(tenant_a, channel=mine["channel"])) == {"Người xin Lan"}
    assert names(_member(tenant_a)) == set()
    assert names(owner_a) == {"Người xin Lan", "Người xin Hoa"}


def test_group_on_two_channels_is_listed_from_the_granted_one(tenant_a, mine, other):
    # The list keeps one copy per group name; the copy kept must be one this member may see.
    ZaloGroup.objects.filter(tenant=tenant_a).update(name="Nhóm chung")
    first, second = sorted((mine, other), key=lambda row: row["groups"].pk)
    for row in (first, second):
        client = auth_client(_member(tenant_a, channel=row["channel"]))
        assert _ids(client, "groups") == {row["groups"].pk}


def test_alert_history_names_only_visible_customers(tenant_a, mine, other):
    UrgentAlert.objects.create(
        tenant=tenant_a, kind="channel_down", key="channel:1:x", title="Kênh"
    )
    client = auth_client(_member(tenant_a, "team_lead", mine["channel"]))
    titles = {a["title"] for a in client.get("/api/ops/alerts/").json()["results"]}
    assert titles == {"Nóng Lan", "Cần Lan", "Kênh"}


def test_aiva_outbox_payloads_are_for_admins(tenant_a, admin_a):
    url = "/api/integrations/aiva/outbox/"
    assert auth_client(admin_a).get(url).status_code == 200
    for role in RESTRICTED:
        assert auth_client(_member(tenant_a, role)).get(url).status_code == 403


def test_assigned_conversation_is_visible_without_a_channel_grant(tenant_a, mine, other):
    staff = _member(tenant_a)
    Conversation.objects.filter(pk=other["conversations"].pk).update(assigned_to=staff)
    client = auth_client(staff)
    assert _ids(client, "conversations") == {other["conversations"].pk}
    assert _ids(client, "contacts") == {other["contact"].pk}
    assert _ids(client, "memories") == {other["memories"].pk}


def test_staff_in_charge_of_the_contact_sees_it(tenant_a, mine, other):
    contact = other["contact"]
    contact.owner_staff_ref = "sale-07"
    contact.save()
    client = auth_client(_member(tenant_a, staff_ref="sale-07"))
    assert _ids(client, "conversations") == {other["conversations"].pk}
    assert _ids(client, "contacts") == {contact.pk}


def test_approval_handed_to_a_staff_ref_stays_visible(tenant_a, mine, other):
    item = other["approvals"]
    item.owner_staff_ref = "sale-07"
    item.save()
    assert _ids(auth_client(_member(tenant_a, staff_ref="sale-07")), "approvals") == {item.pk}
    # The approval alone does not open the whole conversation.
    client = auth_client(_member(tenant_a, staff_ref="sale-07"))
    assert _ids(client, "conversations") == set()


def test_lead_without_conversation_follows_its_contact(tenant_a, mine, other):
    CRSLead.objects.filter(tenant=tenant_a).update(conversation=None)
    client = auth_client(_member(tenant_a, channel=mine["channel"]))
    assert _ids(client, "leads") == {mine["leads"].pk}


def test_a_grant_never_crosses_tenants(tenant_a, tenant_b, mine):
    foreign = _customer(tenant_b, "Ngoài")
    client = auth_client(_member(tenant_a, channel=foreign["channel"], staff_ref="x"))
    for endpoint in LISTS:
        assert _ids(client, endpoint) == set(), endpoint


def test_granting_and_revoking_through_the_api(tenant_a, tenant_b, admin_a, mine):
    staff = _member(tenant_a)
    admin, client = auth_client(admin_a), auth_client(staff)
    url = "/api/channel-members/"
    body = {"user": staff.pk, "channel": mine["channel"].pk}
    assert client.post(url, body).status_code == 403  # nobody grants themselves a channel
    foreign = ChannelFactory(tenant=tenant_b)
    assert admin.post(url, {**body, "channel": foreign.pk}).status_code == 400
    row = admin.post(url, body)
    assert row.status_code == 201
    assert _ids(client, "conversations") == {mine["conversations"].pk}
    assert admin.delete(f"{url}{row.json()['id']}/").status_code == 204
    assert _ids(client, "conversations") == set()
    entry = AuditLog.objects.get(action="channel_member.removed")
    assert entry.changes == {"channel_id": mine["channel"].pk}


def test_every_rule_compiles_and_unknown_models_are_refused(tenant_a, owner_a):
    from django.apps import apps

    staff = _member(tenant_a, staff_ref="s")
    for label in RULES:
        assert list(visible_to(staff, apps.get_model(label).objects.all())) == []
        assert can_see(staff, label, 1) is False
    with pytest.raises(LookupError):
        visible_to(owner_a, Channel.objects.all())


@pytest.mark.parametrize(
    "url", ["/api/conversations/", "/api/contacts/", "/api/approvals/", "/api/dashboard/stats/"]
)
def test_restricted_lists_have_flat_query_cost(tenant_a, mine, url):
    client = auth_client(_member(tenant_a, channel=mine["channel"]))

    def cost():
        with CaptureQueriesContext(connection) as ctx:
            assert client.get(url).status_code == 200
        return len(ctx.captured_queries)

    cost()
    small = cost()
    for contact in ContactFactory.create_batch(20, channel=mine["channel"]):
        message = MessageFactory(conversation=ConversationFactory(contact=contact))
        ApprovalFactory(conversation=message.conversation, contact=contact, message=message)
    assert cost() == small <= 15


@pytest.mark.django_db(transaction=True)
def test_live_events_reach_only_members_who_may_see_the_customer(tenant_a, admin_a):
    mine, other = _customer(tenant_a, "Lan"), _customer(tenant_a, "Hoa")
    staff = _member(tenant_a, channel=mine["channel"])

    async def connect(user):
        comm = WebsocketCommunicator(
            application,
            f"/ws/notifications/?ticket={make_ticket(user)}",
            headers=[(b"origin", b"http://localhost")],
        )
        assert (await comm.connect())[0]
        assert await comm.receive_json_from() == {"type": "hello"}
        return comm

    async def scenario():
        from asgiref.sync import sync_to_async

        staff_ws, admin_ws = await connect(staff), await connect(admin_a)
        await sync_to_async(MessageFactory)(conversation=other["conversations"])
        await sync_to_async(MessageFactory)(conversation=mine["conversations"])
        await sync_to_async(notify)(tenant_a.pk, "ai.control", emergency_stop=False)
        names = [(await admin_ws.receive_json_from()).get("contact_name") for _ in range(3)]
        assert names == ["Khách Hoa", "Khách Lan", None]
        assert (await staff_ws.receive_json_from())["contact_name"] == "Khách Lan"
        assert (await staff_ws.receive_json_from())["type"] == "ai.control"
        await staff_ws.disconnect()
        await admin_ws.disconnect()

    async_to_sync(scenario)()
