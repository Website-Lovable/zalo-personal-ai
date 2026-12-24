"""Đợt C (24/12/2026): ba trang Nhân viên, Nhật ký hệ thống, Cảnh báo khẩn.

Khóa lại các lỗi trong bài chấm điểm 23/12: trang Nhân viên in trùng email và thiếu vai
"Quản trị", nút Xóa không tách khỏi nút thường, "Thao tác nguy hiểm" chỉ là dòng chữ đỏ trần.
"""

import pytest

from common.audit import log_action
from tests.factories import ChannelFactory, ContactFactory, UserFactory

expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def owner():
    # Tên đăng nhập chính là email, đúng như tài khoản thật của chủ dự án.
    return UserFactory(role="owner", username="chu@vidu.test", email="chu@vidu.test")


# --- Nhân viên ------------------------------------------------------------------------


def test_staff_page_prints_an_email_only_once(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/settings/staff")
    card = page.locator(f'.staff-card[data-user="{owner.pk}"]')
    expect(card).to_be_visible()
    assert card.inner_text().count("chu@vidu.test") == 1


def test_staff_page_shows_a_real_name_over_the_login(ui, owner):
    nv = UserFactory(
        tenant=owner.tenant,
        role="staff",
        username="nv-hoa@vidu.test",
        email="nv-hoa@vidu.test",
        first_name="Lê",
        last_name="Hoa",
    )
    page = ui(owner)
    page.goto(page.base + "#/settings/staff")
    card = page.locator(f'.staff-card[data-user="{nv.pk}"]')
    expect(card.locator("strong")).to_have_text("Lê Hoa")
    assert card.inner_text().count("nv-hoa@vidu.test") == 1


def test_role_list_offers_quan_tri(ui, owner):
    nv = UserFactory(tenant=owner.tenant, role="staff", username="nv1")
    page = ui(owner)
    page.goto(page.base + "#/settings/staff")
    expect(page.locator(f"#role_{nv.pk}")).to_be_visible()
    options = page.locator(f"#role_{nv.pk} option").all_text_contents()
    assert options == ["Quản trị", "Trưởng nhóm", "Nhân viên", "Chỉ xem"]


def test_changing_a_role_asks_first_and_can_be_cancelled(ui, owner):
    nv = UserFactory(tenant=owner.tenant, role="staff", username="nv1")
    page = ui(owner)
    page.goto(page.base + "#/settings/staff")
    page.select_option(f"#role_{nv.pk}", "admin")
    dialog = page.locator("dialog.dialog")
    expect(dialog).to_be_visible()
    assert "Quản trị" in dialog.inner_text()
    dialog.get_by_role("button", name="Hủy").click()
    nv.refresh_from_db()
    assert nv.role == "staff"
    expect(page.locator(f"#role_{nv.pk}")).to_have_value("staff")


def test_changing_a_role_saves_when_confirmed(ui, owner):
    nv = UserFactory(tenant=owner.tenant, role="staff", username="nv1")
    page = ui(owner)
    page.goto(page.base + "#/settings/staff")
    page.select_option(f"#role_{nv.pk}", "team_lead")
    page.locator("dialog.dialog").get_by_role("button", name="Đổi vai").click()
    page.get_by_text("Đã đổi vai thành Trưởng nhóm.").wait_for()
    nv.refresh_from_db()
    assert nv.role == "team_lead"


def test_delete_sits_inside_a_marked_danger_zone(ui, owner):
    nv = UserFactory(tenant=owner.tenant, role="staff", username="nv1")
    page = ui(owner)
    page.goto(page.base + "#/settings/staff")
    card = page.locator(f'.staff-card[data-user="{nv.pk}"]')
    zone = card.locator("details.danger-zone")
    expect(zone).to_have_count(1)
    expect(zone.locator(".danger-mark")).to_be_visible()
    # Nút Xóa nằm trong khu đã gấp, không đứng lẫn với nút thường.
    expect(card.get_by_role("button", name="Xóa")).to_have_count(0)
    zone.locator("summary").click()
    expect(zone.get_by_role("button", name="Xóa")).to_be_visible()


def test_delete_still_asks_before_removing_a_person(ui, owner):
    nv = UserFactory(tenant=owner.tenant, role="staff", username="nv1")
    page = ui(owner)
    page.goto(page.base + "#/settings/staff")
    card = page.locator(f'.staff-card[data-user="{nv.pk}"]')
    card.locator("details.danger-zone summary").click()
    card.get_by_role("button", name="Xóa").click()
    dialog = page.locator("dialog.dialog")
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Hủy").click()
    nv.refresh_from_db()
    assert nv.pk is not None


def test_owner_row_has_no_danger_zone(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/settings/staff")
    card = page.locator(f'.staff-card[data-user="{owner.pk}"]')
    expect(card.locator("details.danger-zone")).to_have_count(0)
    assert "(bạn)" in card.inner_text()


def test_staff_page_can_be_searched(ui, owner):
    UserFactory(tenant=owner.tenant, role="staff", username="nv-hoa")
    UserFactory(tenant=owner.tenant, role="staff", username="nv-binh")
    page = ui(owner)
    page.goto(page.base + "#/settings/staff")
    expect(page.locator(".staff-card")).to_have_count(3)
    page.fill('input[data-search-key="staff"]', "nv-binh")
    expect(page.locator(".staff-card")).to_have_count(1)
    assert "nv-binh" in page.locator(".staff-card").inner_text()


def test_locking_a_login_is_offered_before_deleting(ui, owner):
    nv = UserFactory(tenant=owner.tenant, role="staff", username="nv1")
    page = ui(owner)
    page.goto(page.base + "#/settings/staff")
    card = page.locator(f'.staff-card[data-user="{nv.pk}"]')
    card.get_by_role("button", name="Khóa đăng nhập").click()
    page.locator("dialog.dialog").get_by_role("button", name="Khóa", exact=True).click()
    page.get_by_text("Đã khóa đăng nhập.").wait_for()
    nv.refresh_from_db()
    assert nv.is_active is False


# --- Nhật ký hệ thống -----------------------------------------------------------------


def test_audit_log_speaks_vietnamese_not_codes(ui, owner):
    log_action("channel.personal_auto_stopped", tenant=owner.tenant, user=owner)
    page = ui(owner)
    page.goto(page.base + "#/settings/audit")
    card = page.locator('.audit-card[data-action="channel.personal_auto_stopped"]')
    expect(card).to_be_visible()
    assert "Kênh tự dừng vì Zalo hạn chế" in card.inner_text()
    # Khách không phải đọc mã nội bộ.
    expect(card.locator("code")).to_have_count(0)


def test_audit_log_groups_filter_the_list(ui, owner):
    log_action("channel.connected", tenant=owner.tenant, user=owner)
    log_action("billing.order_paid", tenant=owner.tenant, user=owner)
    page = ui(owner)
    page.goto(page.base + "#/settings/audit")
    # Lần đăng nhập của chính test cũng nằm trong nhật ký, nên chỉ cần "nhiều hơn một".
    expect(page.locator(".audit-card").nth(1)).to_be_visible()
    page.locator('#audit-tabs button[data-group="kenh"]').click()
    expect(page.locator(".audit-card")).to_have_count(1)
    assert "Kết nối kênh Zalo" in page.locator(".audit-card").inner_text()


def test_audit_log_can_be_searched_and_says_so_when_empty(ui, owner):
    log_action("channel.connected", tenant=owner.tenant, user=owner)
    page = ui(owner)
    page.goto(page.base + "#/settings/audit")
    page.fill('input[data-search-key="audit"]', "khong-co-gi-the-nay")
    expect(page.locator(".empty")).to_be_visible()
    assert "khong-co-gi-the-nay" in page.locator(".empty").inner_text()


def test_audit_log_shows_what_changed(ui, owner):
    log_action("user.updated", tenant=owner.tenant, user=owner, changes={"role": "admin"})
    page = ui(owner)
    page.goto(page.base + "#/settings/audit")
    details = page.locator('.audit-card[data-action="user.updated"] details')
    details.locator("summary").click()
    text = details.inner_text()
    assert "Vai" in text and "Quản trị" in text


# --- Cảnh báo khẩn --------------------------------------------------------------------


def test_alerts_page_explains_itself_and_lists_history(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/settings/alerts")
    expect(page.locator("#alert-history")).to_be_visible()
    assert "Chưa có cảnh báo khẩn nào" in page.locator("#alert-history").inner_text()
    body = page.locator("main").inner_text()
    assert "Cảnh báo khẩn là gì" in body
    assert "Lịch sử cảnh báo" in body


def test_alert_history_can_be_filtered_by_kind(ui, owner):
    from apps.ops.models import UrgentAlert

    UrgentAlert.objects.create(
        tenant=owner.tenant, kind="channel_down", key="k1", title="Kênh A ngừng"
    )
    UrgentAlert.objects.create(
        tenant=owner.tenant, kind="hot_lead", key="k2", title="Khách muốn mua"
    )
    page = ui(owner)
    page.goto(page.base + "#/settings/alerts")
    expect(page.locator(".alert-card")).to_have_count(2)
    page.locator('#alert-kind-tabs button[data-kind="hot_lead"]').click()
    expect(page.locator(".alert-card")).to_have_count(1)
    assert "Khách muốn mua" in page.locator(".alert-card").inner_text()


def test_turning_every_alert_off_asks_first(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/settings/alerts")
    for box in ("on_human_needed", "on_channel_down", "on_hot_lead"):
        page.locator("#" + box).uncheck()
    page.get_by_role("button", name="Lưu cài đặt", exact=True).click()
    dialog = page.locator("dialog.dialog")
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Hủy").click()
    from apps.ops.models import AlertSettings

    assert AlertSettings.for_tenant(owner.tenant).on_channel_down is True


def test_three_pages_open_without_script_errors(ui, owner):
    page = ui(owner)
    for route in ("#/settings/staff", "#/settings/audit", "#/settings/alerts"):
        page.goto(page.base + route)
        page.wait_for_timeout(400)
    assert page.js_errors == []


def test_three_pages_fit_a_phone(ui, owner):
    UserFactory(tenant=owner.tenant, role="staff", username="nv1")
    log_action("channel.connected", tenant=owner.tenant, user=owner)
    page = ui(owner, mobile=True)
    for route in ("#/settings/staff", "#/settings/audit", "#/settings/alerts"):
        page.goto(page.base + route)
        page.wait_for_timeout(400)
        width = page.evaluate("document.querySelector('main').scrollWidth")
        assert width <= 390, f"{route} tràn ngang: {width}px"
    assert page.js_errors == []


def test_audit_log_is_searched_in_vietnamese_even_without_accents(ui, owner):
    log_action("channel.deleted", tenant=owner.tenant, user=owner)
    page = ui(owner)
    page.goto(page.base + "#/settings/audit")
    for word in ("Xóa kênh", "xoa kenh"):
        page.fill('input[data-search-key="audit"]', word)
        expect(page.locator(".audit-card")).to_have_count(1)
        expect(page.locator(".audit-card strong")).to_have_text("Xóa kênh Zalo")
        page.fill('input[data-search-key="audit"]', "")
        expect(page.locator(".audit-card").nth(1)).to_be_visible()


def test_an_admin_is_not_offered_the_admin_invite(ui, owner):
    page = ui(UserFactory(tenant=owner.tenant, role="admin", username="qt1"))
    page.goto(page.base + "#/settings/staff")
    expect(page.locator("#inv_role")).to_be_visible()
    options = page.locator("#inv_role option").all_text_contents()
    assert options == ["Trưởng nhóm", "Nhân viên", "Chỉ xem"]
    # Quản trị xem được danh sách nhưng không đổi vai, khóa hay xóa ai.
    expect(page.locator(".staff-card select, .staff-card button")).to_have_count(0)


def test_alert_recipient_is_picked_by_name(ui, owner):
    sender = ChannelFactory(tenant=owner.tenant, status="active", name="Trợ lý")
    ContactFactory(channel=sender, display_name="Anh Sơn", zalo_user_id="778899")
    page = ui(owner)
    page.goto(page.base + "#/settings/alerts")
    page.fill("#zalo-id-search", "Sơn")
    expect(page.locator("#zalo-id-results")).to_contain_text("Chọn “Tài khoản gửi” trước đã")
    page.select_option("#notify_channel", str(sender.pk))
    page.fill("#zalo-id-search", "Anh Sơn")
    page.locator("#zalo-id-results").get_by_role("button", name="Anh Sơn").click()
    expect(page.locator("#notify_zalo_user_id")).to_have_value("778899")


def test_alert_checkboxes_have_a_normal_size(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/settings/alerts")
    box = page.locator("#on_hot_lead").bounding_box()
    assert box["width"] <= 24 and box["height"] <= 24
