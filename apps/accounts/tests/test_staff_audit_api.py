"""Đợt C (24/12/2026): tìm kiếm nhân viên và lọc/tìm nhật ký hệ thống.

Ba trang Nhân viên / Nhật ký / Cảnh báo được rà theo con mắt người dùng lần đầu: danh sách
dài phải tìm được và tải thêm được, nhật ký phải lọc được theo nhóm việc.
"""

import ast
import re

import pytest
from django.conf import settings

from apps.accounts.views import AUDIT_GROUPS
from common.audit import log_action
from conftest import auth_client
from tests.factories import TenantFactory, UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner():
    return UserFactory(role="owner", username="chu@vidu.test", email="chu@vidu.test")


# --- /api/users/ ----------------------------------------------------------------------


def test_users_can_be_searched_by_name_and_email(owner):
    UserFactory(tenant=owner.tenant, role="staff", username="nv1", email="hoa@vidu.test")
    UserFactory(
        tenant=owner.tenant, role="staff", username="nv2", first_name="Trần", last_name="Bình"
    )
    client = auth_client(owner)

    by_email = client.get("/api/users/?search=hoa@vidu.test").json()
    assert [u["username"] for u in by_email["results"]] == ["nv1"]

    by_name = client.get("/api/users/?search=Bình").json()
    assert [u["username"] for u in by_name["results"]] == ["nv2"]


def test_user_search_never_crosses_tenants(owner):
    other = TenantFactory(name="Khách khác")
    UserFactory(tenant=other, role="staff", username="nv-ngoai", email="hoa@vidu.test")
    rows = auth_client(owner).get("/api/users/?search=hoa@vidu.test").json()
    assert rows["count"] == 0


def test_users_are_listed_owner_first(owner):
    UserFactory(tenant=owner.tenant, role="viewer", username="aaa-xem")
    UserFactory(tenant=owner.tenant, role="admin", username="zzz-quantri")
    roles = [u["role"] for u in auth_client(owner).get("/api/users/").json()["results"]]
    assert roles == ["owner", "admin", "viewer"]


def test_users_can_be_filtered_by_role(owner):
    UserFactory(tenant=owner.tenant, role="staff", username="nv1")
    rows = auth_client(owner).get("/api/users/?role=staff").json()
    assert [u["username"] for u in rows["results"]] == ["nv1"]


def test_owner_can_lock_a_staff_login_without_deleting(owner):
    staff = UserFactory(tenant=owner.tenant, role="staff", username="nv1")
    r = auth_client(owner).patch(f"/api/users/{staff.pk}/", {"is_active": False}, format="json")
    assert r.status_code == 200
    staff.refresh_from_db()
    assert staff.is_active is False and staff.pk is not None


def test_invites_can_be_searched_by_email(owner):
    client = auth_client(owner)
    client.post("/api/invites/", {"email": "moi1@vidu.test", "role": "staff"}, format="json")
    client.post("/api/invites/", {"email": "moi2@vidu.test", "role": "admin"}, format="json")
    rows = client.get("/api/invites/?search=moi2").json()
    assert [i["email"] for i in rows["results"]] == ["moi2@vidu.test"]


# --- /api/audit-log/ ------------------------------------------------------------------


def test_audit_log_filters_by_group(owner):
    log_action("channel.connected", tenant=owner.tenant, user=owner)
    log_action("user.created", tenant=owner.tenant, user=owner)
    log_action("billing.order_paid", tenant=owner.tenant, user=owner)
    client = auth_client(owner)

    assert [e["action"] for e in client.get("/api/audit-log/?group=kenh").json()["results"]] == [
        "channel.connected"
    ]
    people = client.get("/api/audit-log/?group=nguoi_dung").json()
    # "channel_member." is in the people group but "channel." must not leak into it.
    assert [e["action"] for e in people["results"]] == ["user.created"]
    assert client.get("/api/audit-log/?group=khong_co_nhom").json()["count"] == 3


def test_audit_log_searches_action_and_person(owner):
    other = UserFactory(tenant=owner.tenant, role="staff", username="nv-hoa")
    log_action("channel.connected", tenant=owner.tenant, user=other)
    log_action("user.created", tenant=owner.tenant, user=owner)
    client = auth_client(owner)

    by_person = client.get("/api/audit-log/?q=nv-hoa").json()
    assert [e["action"] for e in by_person["results"]] == ["channel.connected"]
    by_action = client.get("/api/audit-log/?q=user.created").json()
    assert [e["action"] for e in by_action["results"]] == ["user.created"]


def test_audit_log_rows_carry_the_person_name(owner):
    owner.first_name, owner.last_name = "Nguyễn", "Sơn"
    owner.save(update_fields=["first_name", "last_name"])
    log_action("user.updated", tenant=owner.tenant, user=owner)
    row = auth_client(owner).get("/api/audit-log/").json()["results"][0]
    assert row["name"] == "Nguyễn Sơn" and row["username"] == "chu@vidu.test"


def test_audit_log_next_is_a_url_that_keeps_the_filters(owner):
    for _ in range(3):
        log_action("channel.connected", tenant=owner.tenant, user=owner)
    client = auth_client(owner)
    first = client.get("/api/audit-log/?page_size=2&group=kenh&q=channel").json()
    assert len(first["results"]) == 2
    assert first["next"].startswith("/api/audit-log/?")
    assert "group=kenh" in first["next"] and "offset=2" in first["next"]

    second = client.get(first["next"]).json()
    assert len(second["results"]) == 1 and second["next"] is None
    assert first["results"][0]["id"] not in {e["id"] for e in second["results"]}


def test_audit_log_search_never_crosses_tenants(owner):
    other_owner = UserFactory(role="owner", username="chu-khac")
    log_action("channel.connected", tenant=other_owner.tenant, user=other_owner)
    rows = auth_client(owner).get("/api/audit-log/?q=channel").json()
    assert rows["count"] == 0


def test_audit_log_search_uses_the_codes_sent_for_a_vietnamese_word(owner):
    """The UI turns "xóa kênh" into codes; the server must also keep them for "Tải thêm"."""
    for _ in range(3):
        log_action("channel.deleted", tenant=owner.tenant, user=owner)
    log_action("user.created", tenant=owner.tenant, user=owner)
    client = auth_client(owner)
    params = {"q": "xóa kênh", "codes": "channel.deleted", "page_size": 2}
    first = client.get("/api/audit-log/", params).json()
    assert first["count"] == 3
    second = client.get(first["next"]).json()
    assert [e["action"] for e in second["results"]] == ["channel.deleted"]


def _audit_codes_in_source() -> set[str]:
    """Every literal action code passed to ``log_action`` in the application code."""
    codes = set()
    for path in (settings.BASE_DIR / "apps").rglob("*.py"):
        if "tests" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and node.args):
                continue
            if getattr(node.func, "id", getattr(node.func, "attr", "")) != "log_action":
                continue
            action = node.args[0]
            options = [action.body, action.orelse] if isinstance(action, ast.IfExp) else [action]
            codes |= {o.value for o in options if isinstance(o, ast.Constant)}
    return codes


def test_every_audit_code_has_a_vietnamese_name_and_a_group():
    staff_js = settings.BASE_DIR / "apps/dashboard/static/dashboard/js/staff.js"
    named = set(re.findall(r'^  "([a-z_.]+)": "', staff_js.read_text(encoding="utf-8"), re.M))
    codes = _audit_codes_in_source()
    assert len(codes) > 80  # the scan itself still works
    assert codes - named == set()
    prefixes = tuple(p for group in AUDIT_GROUPS.values() for p in group)
    assert {c for c in codes if not c.startswith(prefixes)} == set()


# --- Invites never hand out more power than the sender has ------------------------------


def test_an_admin_cannot_invite_an_owner_or_another_admin(owner):
    client = auth_client(UserFactory(tenant=owner.tenant, role="admin"))
    for role in ("owner", "admin"):
        assert client.post("/api/invites/", {"role": role}, format="json").status_code == 400
    assert client.post("/api/invites/", {"role": "team_lead"}, format="json").status_code == 201


def test_the_owner_can_invite_an_admin_but_not_a_second_owner(owner):
    client = auth_client(owner)
    assert client.post("/api/invites/", {"role": "admin"}, format="json").status_code == 201
    assert client.post("/api/invites/", {"role": "owner"}, format="json").status_code == 400
