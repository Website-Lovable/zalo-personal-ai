"""Đợt B (23-24/12/2026) — bốn lỗi giao diện về quy tắc trả lời và cách hiện tiền:

1. quy tắc mới tạo không bao giờ chạy, lại không có nút Sửa;
2. nút khóa "Xuất CSV" bấm không ra gì, không nói vì sao khóa;
3. hai cách tính tiền đá nhau (gói phẳng vs chi phí theo lượt gọi AI);
4. thẻ "Giá trị tháng này" luôn bằng 0 mà không nói vì sao.
"""

import pytest
from django.utils import timezone

from apps.permissions.models import PermissionRule
from tests.factories import ChannelFactory, UserFactory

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


# --- 1. Quy tắc trả lời ------------------------------------------------------------------


def _blocked_pair(tenant):
    """Đúng cảnh khách gặp: một quy tắc không điều kiện ở trên, quy tắc mới ở dưới."""
    top = PermissionRule.objects.create(
        tenant=tenant, name="Tự trả lời mọi tin riêng", priority=100, action="auto_reply"
    )
    mine = PermissionRule.objects.create(
        tenant=tenant, name="Khách hỏi giá cần duyệt", priority=10, action="need_approval"
    )
    return top, mine


def test_a_rule_that_never_runs_says_so_and_can_be_moved_up(ui, owner):
    top, mine = _blocked_pair(owner.tenant)
    page = ui(owner)
    page.goto(page.base + "#/settings/rules")

    warn = page.locator(f'[data-rule="{mine.pk}"] .rule-shadow')
    expect(warn).to_be_visible(timeout=10000)
    expect(warn).to_contain_text("không bao giờ chạy")
    expect(warn).to_contain_text(top.name)
    # The rule that does run carries no warning.
    assert page.locator(f'[data-rule="{top.pk}"] .rule-shadow').count() == 0

    warn.get_by_text("Đưa lên trên cùng").click()
    expect(page.locator(f'[data-rule="{mine.pk}"] .rule-shadow')).to_have_count(0, timeout=10000)
    mine.refresh_from_db()
    assert mine.priority > top.priority
    assert page.js_errors == []


def test_a_rule_can_be_edited_from_the_list(ui, owner):
    _, mine = _blocked_pair(owner.tenant)
    page = ui(owner)
    page.goto(page.base + "#/settings/rules")

    page.locator(f'[data-rule="{mine.pk}"]').get_by_text("Sửa", exact=True).click()
    expect(page.locator("#rule_edit_name")).to_be_visible(timeout=10000)
    page.fill("#rule_edit_name", "Khách hỏi giá — cần duyệt")
    page.fill("#rule_edit_keywords", "giá, báo giá")
    page.fill("#rule_edit_priority", "150")
    page.get_by_text("Lưu quy tắc").click()

    expect(page.locator(f'[data-rule="{mine.pk}"]')).to_contain_text("ưu tiên 150", timeout=10000)
    mine.refresh_from_db()
    assert mine.name == "Khách hỏi giá — cần duyệt"
    assert mine.keyword_triggers == ["giá", "báo giá"]
    assert page.js_errors == []


def test_the_list_says_rules_are_read_top_down(ui, owner):
    _blocked_pair(owner.tenant)
    page = ui(owner)
    page.goto(page.base + "#/settings/rules")

    expect(page.locator("#rules-order-note")).to_contain_text("ĐẦU TIÊN", timeout=10000)
    assert page.locator(".rule-order").first.inner_text() == "#1"


# --- 2. Nút khóa "Xuất CSV" ---------------------------------------------------------------


def test_locked_export_explains_itself_and_leads_to_the_plans(ui, owner):
    page = ui(owner)  # a new tenant is on Base, where the export is locked
    page.goto(page.base + "#/analytics")

    btn = page.locator("#export-locked")
    expect(btn).to_be_visible(timeout=10000)
    assert btn.is_enabled(), "nút khóa phải bấm được thì mới nói ra được lý do"

    btn.click()
    dialog = page.locator("dialog.dialog")
    expect(dialog).to_be_visible(timeout=10000)
    expect(dialog).to_contain_text("Xuất báo cáo CSV")
    expect(dialog).to_contain_text("Pro")
    expect(dialog).to_contain_text("Base")
    dialog.get_by_role("button", name="Xem các gói").click()

    page.wait_for_timeout(500)
    assert page.url.endswith("#/plan")
    assert page.js_errors == []


# --- 3. Hai cách tính tiền đá nhau ---------------------------------------------------------


def test_customer_sees_uses_not_a_second_bill(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/settings/ai?tab=skills")
    expect(page.locator("#plan-is-the-bill")).to_be_visible(timeout=10000)
    expect(page.locator("#plan-is-the-bill")).to_contain_text("chỉ trả tiền gói hằng tháng")
    expect(page.locator("#skill-uses")).to_contain_text("Đã dùng trong tháng")
    assert page.locator("#skill-cost").count() == 0
    text = page.locator("main").inner_text()
    assert "Chi phí ước tính tháng" not in text
    assert page.js_errors == []


def test_platform_staff_still_sees_the_supplier_cost(ui, staff):
    page = ui(staff)
    page.goto(page.base + "#/settings/ai?tab=skills")
    expect(page.locator("#skill-cost")).to_be_visible(timeout=10000)
    expect(page.locator("#skill-cost")).to_contain_text("Khách thuê không trả khoản này")
    assert page.locator("#plan-is-the-bill").count() == 0


def test_plan_page_says_the_plan_price_is_all_you_pay(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/plan")
    note = page.locator("#plan-is-all-you-pay")
    expect(note).to_be_visible(timeout=10000)
    expect(note).to_contain_text("toàn bộ số tiền bạn trả")


# --- 4. Thẻ "Giá trị tháng này" bằng 0 -----------------------------------------------------


def test_value_card_explains_a_month_with_no_real_activity(ui, owner):
    page = ui(owner)
    page.goto(page.base + "#/")

    expect(page.locator("#value-empty")).to_be_visible(timeout=10000)
    expect(page.locator("#value-empty")).to_contain_text("chưa trả lời khách thật nào")
    # No wall of zeros next to the explanation.
    assert page.locator(".value-card .value-grid").count() == 0
    note = page.locator("#value-note").inner_text()
    assert "Chỉ tính dữ liệu thật" in note
    assert page.js_errors == []
