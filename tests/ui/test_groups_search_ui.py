"""Ô tìm nhóm trên trang "Nhóm Zalo": gõ phải mượt, không nhấp nháy, không mất con trỏ.

Lỗi gốc (23/12/2026, anh Sơn): chủ tài khoản có hàng trăm nhóm, gõ vào ô tìm nhóm thì màn hình
nhấp nháy. Hai nguyên nhân đo được:
  1. Tìm kiếm phân biệt dấu, nên gõ "hoc vien" ra 0 kết quả: danh sách 50 dòng bị thay bằng ô
     "không có nhóm nào khớp" rồi lại đầy lên, trang co giãn liên tục (4060px ↔ 850px).
  2. Một sự kiện trực tiếp (websocket) trong lúc đang gõ vẽ lại cả trang, dựng lại ô tìm kiếm,
     mất con trỏ giữa chừng.
"""

import pytest

from apps.groups.models import GroupStatus, ZaloGroup
from tests.factories import ChannelFactory, UserFactory

expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.django_db(transaction=True)

GROUPS = 120
PAGE = 50  # common/pagination.py: một trang 50 dòng, phần còn lại nằm sau nút "Tải thêm"


@pytest.fixture
def owner():
    owner = UserFactory(role="owner")
    channel = ChannelFactory(tenant=owner.tenant, channel_type="zalo_personal", status="active")
    ZaloGroup.objects.bulk_create(
        [
            ZaloGroup(
                tenant=owner.tenant,
                channel=channel,
                zalo_group_id=f"g{n}",
                name=f"Nhóm học viên số {n}" if n % 2 else f"Khách hàng thân thiết {n}",
                status=GroupStatus.ACTIVE if n < 5 else GroupStatus.OFF,
                member_count=20 + n,
            )
            for n in range(GROUPS)
        ]
    )
    return owner


def _open_group_tab(page):
    page.goto(page.base + "#/groups")
    page.get_by_role("button", name=f"Nhóm ({GROUPS})").click()
    box = page.locator("input[type=search]")
    expect(box).to_be_visible()
    return box


def test_typing_filters_without_accents_and_never_blanks_the_list(ui, owner):
    page = ui(owner)
    calls = []
    page.on("request", lambda r: calls.append(r.url) if "/api/groups/?" in r.url else None)
    box = _open_group_tab(page)
    expect(page.locator("details.group-row").first).to_be_visible()

    box.click()
    before = len(calls)
    heights, row_counts = [], []
    for char in "hoc vien":  # gõ không dấu, đúng như người dùng thật
        page.keyboard.type(char)
        page.wait_for_timeout(400)  # dài hơn debounce 300ms: mỗi ký tự là một lần tìm
        heights.append(page.evaluate("document.body.scrollHeight"))
        row_counts.append(page.locator("details.group-row").count())

    # Không dấu vẫn ra nhóm có dấu, và danh sách không lần nào rỗng giữa chừng.
    assert min(row_counts) > 0, row_counts
    expect(page.locator("details.group-row").first).to_contain_text("Nhóm học viên")
    assert page.locator("details.group-row").count() == PAGE
    # Trang không co giãn kiểu nhấp nháy: chiều cao chỉ đổi khi tập kết quả thật sự đổi.
    assert len(set(heights)) <= 2, heights
    # Con trỏ vẫn ở trong ô, đúng cuối từ đang gõ.
    assert page.evaluate("document.activeElement.type") == "search"
    assert page.evaluate("document.activeElement.selectionStart") == len("hoc vien")

    # Gõ thêm dấu cách thừa: danh sách đã đúng rồi nên không gọi lại API.
    typed = len(calls) - before
    page.keyboard.type(" ")
    page.wait_for_timeout(600)
    assert len(calls) - before == typed, calls[before:]
    # Mỗi từ khóa chỉ gọi API một lần (ký tự dấu cách không tạo thêm lần gọi).
    assert typed == len(set(calls[before:])) == 7, calls[before:]
    assert page.js_errors == []


def test_a_live_event_while_typing_keeps_the_caret_in_the_search_box(ui, owner):
    page = ui(owner)
    box = _open_group_tab(page)
    box.click()
    page.keyboard.type("hoc vien")
    page.wait_for_timeout(600)
    # Sự kiện trực tiếp y như websocket gửi tới khi đang gõ.
    page.evaluate("onEvent({type: 'group.updated', id: 1})")
    page.wait_for_timeout(1500)
    assert page.locator("input[type=search]").input_value() == "hoc vien"
    assert page.evaluate("document.activeElement.type") == "search"
    assert page.evaluate("document.activeElement.selectionStart") == len("hoc vien")
    # Trang không bị xóa trắng: danh sách vẫn đang hiện.
    assert page.locator("details.group-row").count() == PAGE
    assert page.js_errors == []
