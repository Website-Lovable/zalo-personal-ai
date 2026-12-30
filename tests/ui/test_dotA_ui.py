"""Đợt A (sửa lỗi giao diện nặng nhất, 23/12/2026) — mỗi ca gắn với một lỗi trong báo cáo
chấm điểm giao diện: màn "Thêm" vỡ, chip trạng thái nói sai sự thật, thuật ngữ nội bộ lọt
ra giao diện khách, thẻ giá trị tự mâu thuẫn, quy tắc mới không bao giờ chạy, và năm lỗi của
trang Quản trị nền tảng.
"""

import pytest
from django.utils import timezone

from tests.factories import ChannelFactory, TenantFactory, UserFactory

expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def owner():
    user = UserFactory(role="owner")
    ChannelFactory(
        tenant=user.tenant, name="Kênh chính", status="active", connected_at=timezone.now()
    )
    return user


@pytest.fixture
def staff():
    user = UserFactory(role="owner", is_staff=True)
    ChannelFactory(
        tenant=user.tenant, name="Kênh chính", status="active", connected_at=timezone.now()
    )
    return user


@pytest.fixture
def renter():
    """A paying customer's tenant: the one the operator table lets you act on."""
    tenant = TenantFactory(name="Khách thuê A")
    UserFactory(role="owner", tenant=tenant)
    return tenant


# --- 1. Màn "Thêm" vỡ: biểu tượng chiếm trọn màn ------------------------------------------


@pytest.mark.parametrize("mobile", [True, False])
def test_more_icons_are_small(ui, owner, mobile):
    page = ui(owner, mobile=mobile)
    page.goto(page.base + "#/more")
    expect(page.locator(".list .list-item").first).to_be_visible()
    icons = page.locator(".list .list-item svg")
    assert icons.count() >= 5
    for i in range(icons.count()):
        box = icons.nth(i).bounding_box()
        assert box["width"] <= 28 and box["height"] <= 28, box
    assert page.js_errors == []


def test_more_fits_in_two_screens(ui, owner):
    """Trước Đợt A phải cuộn khoảng tám màn mới tới Cài đặt."""
    page = ui(owner, mobile=True)
    page.goto(page.base + "#/more")
    expect(page.locator(".list .list-item").first).to_be_visible()
    height = page.evaluate("document.body.scrollHeight")
    assert height <= 844 * 2, height
    expect(page.locator("a[href='#/settings']").last).to_be_visible()


def test_more_rows_are_one_line_each(ui, owner):
    page = ui(owner, mobile=True)
    page.goto(page.base + "#/more")
    expect(page.locator(".list .list-item").first).to_be_visible()
    for i in range(page.locator(".list .list-item").count()):
        box = page.locator(".list .list-item").nth(i).bounding_box()
        assert box["height"] <= 96, box


# --- 2. Chip trạng thái kênh nói đúng sự thật ---------------------------------------------


def test_never_connected_channel_is_not_green(ui, owner):
    ch = ChannelFactory(
        tenant=owner.tenant, name="Zalo OA chưa nối", status="active", connected_at=None
    )
    page = ui(owner)
    page.goto(page.base + "#/channels")
    chip = page.locator(f"#status-chip-{ch.pk}")
    expect(chip).to_have_text("Chưa kết nối", timeout=10000)
    assert "ok" not in (chip.get_attribute("class") or "")
    assert page.js_errors == []


def test_down_channel_shows_the_health_sentence(ui, owner):
    ch = ChannelFactory(
        tenant=owner.tenant,
        name="Kênh rớt",
        status="disconnected",
        connected_at=timezone.now(),
    )
    page = ui(owner)
    page.goto(page.base + "#/channels")
    expect(page.locator(f"#status-chip-{ch.pk}")).to_have_text("Chưa kết nối", timeout=10000)
    expect(page.locator(f"#health-note-{ch.pk}")).to_contain_text("kết nối")
    assert page.js_errors == []


def test_quiet_connected_channel_is_green_without_a_warning(ui, owner):
    ch = ChannelFactory(
        tenant=owner.tenant, name="Kênh vắng", status="active", connected_at=timezone.now()
    )
    page = ui(owner)
    page.goto(page.base + "#/channels")
    chip = page.locator(f"#status-chip-{ch.pk}")
    expect(chip).to_have_text("Hoạt động · Bình thường", timeout=10000)
    assert "ok" in chip.get_attribute("class").split()
    expect(page.locator(f"#health-note-{ch.pk}")).to_have_count(0)
    assert page.js_errors == []


# --- 3. Thuật ngữ nội bộ không lọt ra giao diện khách -------------------------------------

LEAKS = ["Claude API", "GROQ_API_KEY", "ElevenLabs", "Quy chế v3", "zalo_personal", "AIVA"]


@pytest.mark.parametrize("route", ["#/analytics", "#/settings", "#/help/terms", "#/settings/ai"])
def test_customer_screens_have_no_internal_words(ui, owner, route):
    page = ui(owner)
    page.goto(page.base + route)
    page.wait_for_timeout(600)
    text = page.locator("main").inner_text()
    assert not [w for w in LEAKS if w in text], [w for w in LEAKS if w in text]
    assert page.js_errors == []


def test_platform_staff_still_sees_the_api_numbers(ui, staff):
    page = ui(staff)
    page.goto(page.base + "#/analytics")
    expect(page.locator("#llm-usage")).to_be_visible()


def test_aiva_page_is_closed_to_a_customer(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/settings/aiva")
    page.wait_for_timeout(500)
    assert page.url.endswith("#/settings")
    assert "AIVA" not in page.locator("main").inner_text()


# --- 4. Thẻ "Giá trị tháng này" không tự mâu thuẫn ----------------------------------------


def test_value_card_and_demo_banner_do_not_contradict(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/")
    expect(page.locator(".value-card")).to_be_visible(timeout=10000)
    note = page.locator("#value-note").inner_text()
    assert "Chỉ tính dữ liệu thật" in note
    # The demo banner, when shown, must come after the card it does not describe.
    banner = page.locator("#demo-notice")
    if banner.count():
        card_y = page.locator(".value-card").bounding_box()["y"]
        assert banner.bounding_box()["y"] > card_y


# --- 5. Quy tắc trả lời mới phải được xét trước quy tắc có sẵn ----------------------------


def test_new_rule_priority_beats_the_built_in_one(ui, owner):
    from apps.permissions.models import PermissionRule

    PermissionRule.objects.create(
        tenant=owner.tenant, name="Có sẵn", priority=100, action="need_approval"
    )
    page = ui(owner)
    page.goto(page.base + "#/settings/rules")
    expect(page.locator("#rule_priority")).to_be_visible()
    assert int(page.locator("#rule_priority").input_value()) > 100
    expect(page.locator("#rule-priority-hint")).to_contain_text("xét trước")
    assert page.js_errors == []


# --- 6-10. Quản trị nền tảng ---------------------------------------------------------------


def test_tenant_actions_reachable_on_a_phone(ui, staff, renter):
    page = ui(staff, mobile=True)
    page.goto(page.base + "#/operator")
    expect(page.locator("#tenants-table")).to_be_visible(timeout=10000)
    row = page.locator("#tenants-table tbody tr", has_text="Khách thuê A")
    expect(row.get_by_text("Xem với tư cách khách")).to_be_visible()
    expect(row.locator("summary", has_text="Thao tác nguy hiểm")).to_be_visible()
    assert page.js_errors == []


def test_plan_column_is_readable(ui, staff, renter):
    page = ui(staff)
    page.goto(page.base + "#/operator")
    expect(page.locator("#tenants-table")).to_be_visible(timeout=10000)
    sel = page.locator("#tenants-table .tier-select").first
    assert sel.bounding_box()["width"] >= 100, sel.bounding_box()


def test_plan_change_needs_a_save_button(ui, staff, renter):
    """Chọn trong ô không đổi gói: phải bấm Lưu gói rồi xác nhận."""
    page = ui(staff)
    page.goto(page.base + "#/operator")
    expect(page.locator("#tenants-table")).to_be_visible(timeout=10000)
    save = page.locator(f"#tier-save-{renter.pk}")
    assert "hidden" in (save.get_attribute("class") or "")
    page.select_option(f"#tier_{renter.pk}", "pro")
    expect(save).to_be_visible()
    renter.refresh_from_db()
    assert renter.subscription_tier == "basic"
    assert page.js_errors == []


def test_delete_tenant_is_behind_a_fold(ui, staff, renter):
    page = ui(staff)
    page.goto(page.base + "#/operator")
    expect(page.locator("#tenants-table")).to_be_visible(timeout=10000)
    fold = page.locator(f"#danger-{renter.pk}")
    expect(fold.locator("summary")).to_have_text("Thao tác nguy hiểm")
    assert fold.locator("button", has_text="Xóa hẳn tài khoản này").is_hidden()


def test_platform_health_lines_have_spaces(ui, staff):
    page = ui(staff)
    page.goto(page.base + "#/operator/health")
    expect(page.locator(".card", has_text="Dịch vụ chung")).to_be_visible(timeout=10000)
    line = page.locator(".list-item.row", has_text="Máy đang phục vụ").first
    assert "Máy đang phục vụ " in line.inner_text().replace("\n", " ")
    expect(page.locator("#op-health-refresh")).to_be_visible()
    assert page.js_errors == []


def test_incident_card_leads_to_that_customer(ui, staff):
    ChannelFactory(
        tenant=staff.tenant, name="Kênh hỏng", status="disconnected", connected_at=timezone.now()
    )
    page = ui(staff)
    page.goto(page.base + "#/operator/health")
    card = page.locator(".card", has_text="Tài khoản đang có sự cố")
    expect(card.get_by_text("Mở khách này").first).to_be_visible(timeout=10000)
    card.get_by_text("Mở khách này").first.click()
    expect(page.locator(".monitor-card").first).to_be_visible(timeout=10000)
    assert page.js_errors == []
