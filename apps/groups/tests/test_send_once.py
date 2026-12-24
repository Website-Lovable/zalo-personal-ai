"""A group draft is sent at most once and only by people allowed to send (24/12/2026)."""

import pytest

from apps.channels.providers.personal_unofficial import adapter as adapter_module
from apps.groups import services
from apps.groups.models import GroupReplyDraft, GroupStatus
from apps.groups.tests.test_views import _draft, _group
from common.models import AuditLog
from conftest import auth_client
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db


class _Adapter:
    """Counts sends; ``during`` runs while the first message is on its way to Zalo."""

    def __init__(self, during=None, error=None):
        self.sent, self.during, self.error = 0, during, error

    def send_group_text(self, *args, **kwargs):
        self.sent += 1
        during, self.during = self.during, None
        if during:
            during()
        if self.error:
            raise self.error

        class Result:
            ok, error, message_id, cli_message_id = True, "", "m1", "c1"

        return Result()


@pytest.fixture
def draft(tenant_a):
    return _draft(_group(tenant_a, status=GroupStatus.ACTIVE))


def test_second_click_while_sending_does_not_send_again(draft, owner_a, monkeypatch):
    same = GroupReplyDraft.objects.get(pk=draft.pk)  # what the second request loaded

    def second_click():
        with pytest.raises(services.SendNotAllowed):
            services.send_draft(same, text="x", user=owner_a)
        with pytest.raises(services.SendNotAllowed):
            services.reject_draft(same, user=owner_a)

    fake = _Adapter(during=second_click)
    monkeypatch.setattr(adapter_module, "get_adapter", lambda: fake)
    services.send_draft(draft, text="Chào nhóm", user=owner_a)
    assert fake.sent == 1
    draft.refresh_from_db()
    assert draft.status == GroupReplyDraft.Status.SENT


def test_a_failed_send_goes_back_to_the_queue(draft, owner_a, monkeypatch):
    fake = _Adapter(error=adapter_module.SidecarError("mất mạng"))
    monkeypatch.setattr(adapter_module, "get_adapter", lambda: fake)
    with pytest.raises(services.SendNotAllowed):
        services.send_draft(draft, text="Chào nhóm", user=owner_a)
    draft.refresh_from_db()
    assert draft.status == GroupReplyDraft.Status.PENDING and draft.handled_by is None


@pytest.mark.parametrize("role,status", [("viewer", 403), ("staff", 403), ("admin", 200)])
def test_who_may_act_on_a_group_draft(draft, tenant_a, role, status):
    client = auth_client(UserFactory(tenant=tenant_a, role=role))
    assert client.post(f"/api/group-drafts/{draft.pk}/reject/").status_code == status
    logged = AuditLog.objects.filter(action="zalo_group.draft_rejected", tenant=tenant_a)
    assert logged.count() == (1 if status == 200 else 0)


def test_another_company_never_reaches_the_draft(draft, client_b):
    assert client_b.post(f"/api/group-drafts/{draft.pk}/send/", {"text": "x"}).status_code == 404
