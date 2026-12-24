"""V6.0 phase 1 admin UI: "Hôm nay", "Việc cần làm", the two-pane inbox, dialogs, menu by role."""

import pytest
from django.utils import timezone

from apps.conversations.models import PendingOwnerSend
from apps.permissions.models import ApprovalQueue
from tests.factories import (
    ApprovalFactory,
    ChannelFactory,
    ContactFactory,
    ConversationFactory,
    MessageFactory,
    UserFactory,
)

expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.django_db(transaction=True)

ROUTES = [
    "#/",
    "#/work",
    "#/approvals",
    "#/conversations",
    "#/contacts",
    "#/owner-sends",
    "#/channels",
    "#/channels/connect",
    "#/groups",
    "#/analytics",
    "#/more",
    "#/settings",
    "#/settings/ai",
    "#/settings/rules",
    "#/settings/aiva",
    "#/settings/account",
    "#/plan",
    "#/settings/staff",
    "#/settings/audit",
    "#/settings/kpi",
]


@pytest.fixture
def shop():
    """An owner with one channel, three conversations and one item in every work queue."""
    owner = UserFactory(role="owner")
    channel = ChannelFactory(tenant=owner.tenant, channel_type="zalo_personal", status="active")
    convs = []
    for name in ("Khách Hỏi Giá", "Khách Đòi Gặp", "Khách Đã Xong"):
        contact = ContactFactory(channel=channel, display_name=name)
        conv = ConversationFactory(contact=contact, last_message_at=timezone.now())
        convs.append(conv)
    asked = MessageFactory(conversation=convs[0], content="Học phí khóa AI bao nhiêu?")
    convs[0].is_hot_lead = True
    convs[0].save(update_fields=["is_hot_lead"])
    human = MessageFactory(conversation=convs[1], content="Cho tôi gặp người thật")
    MessageFactory(conversation=convs[2], content="Cảm ơn")
    MessageFactory(
        conversation=convs[2],
        direction="outbound",
        content="Dạ không có gì ạ",
        is_ai_generated=True,
    )
    ApprovalFactory(message=asked, conversation=convs[0], contact=convs[0].contact)
    ApprovalFactory(
        message=human,
        conversation=convs[1],
        contact=convs[1].contact,
        kind=ApprovalQueue.Kind.ESCALATION,
        proposed_response="",
    )
    PendingOwnerSend.objects.create(
        tenant=owner.tenant,
        channel=channel,
        conversation=convs[0],
        reply_to=asked,
        draft_text="Dạ học phí là ... (chờ anh chốt)",
    )
    return owner, channel, convs


def test_every_page_opens_without_script_errors(ui, shop):
    owner, _, _ = shop
    page = ui(owner)
    for route in ROUTES:
        page.goto(page.base + route)
        page.wait_for_selector("main")
        page.wait_for_timeout(250)
    assert page.js_errors == []


def test_today_points_to_the_work_waiting(ui, shop):
    owner, _, _ = shop
    page = ui(owner)
    cta = page.locator("a.work-cta")
    cta.wait_for()
    assert "3" in cta.inner_text()  # 1 draft + 1 escalation + 1 owner send
    assert "1 khách cần người" in cta.inner_text()
    assert page.locator("nav [data-badge=work_total]").inner_text() == "3"


def test_work_inbox_merges_every_queue(ui, shop):
    owner, _, _ = shop
    page = ui(owner)
    page.goto(page.base + "#/work")
    page.get_by_text("Khách cần người xử lý (1)").wait_for()
    text = page.locator("main").inner_text()
    assert "Tin AI soạn chờ duyệt (1)" in text
    assert "Bản nháp chủ tự gửi (1)" in text
    # The owner-send card says who to send it to and what the customer asked.
    assert "Học phí khóa AI bao nhiêu?" in text
    page.get_by_role("button", name="Cần người xử lý (1)").click()
    page.wait_for_url("**#/work?tab=human")
    page.wait_for_timeout(300)
    text = page.locator("main").inner_text()
    assert "Khách Đòi Gặp" in text and "Bản nháp chủ tự gửi" not in text


def test_inbox_shows_list_and_chat_side_by_side_and_filters(ui, shop):
    owner, _, convs = shop
    page = ui(owner)
    page.goto(page.base + f"#/conversations/{convs[0].id}")
    page.locator("#inbox-chat .bubble").first.wait_for()
    assert page.locator("#inbox-list").is_visible() and page.locator("#inbox-chat").is_visible()
    row = page.locator(f".inbox-row[data-id='{convs[0].id}']")
    assert "selected" in row.get_attribute("class")
    assert "Học phí khóa AI bao nhiêu?" in row.inner_text()
    # A reply being typed survives opening another conversation and coming back.
    page.fill("#inbox-chat .composer textarea", "Bản nháp đang gõ")
    page.locator(f".inbox-row[data-id='{convs[2].id}']").click()
    page.wait_for_url(f"**#/conversations/{convs[2].id}")
    page.locator(f".inbox-row[data-id='{convs[0].id}']").click()
    expect(page.locator("#inbox-chat .composer textarea")).to_have_value("Bản nháp đang gõ")
    # "Chưa trả lời" hides the conversation whose last message is the AI's answer.
    page.get_by_role("button", name="Chưa trả lời").click()
    expect(page.locator(f".inbox-row[data-id='{convs[2].id}']")).to_have_count(0)
    expect(page.locator(".inbox-row")).to_have_count(2)


def test_inbox_on_a_phone_shows_one_pane_with_a_back_button(ui, shop):
    owner, _, convs = shop
    page = ui(owner, mobile=True)
    page.goto(page.base + f"#/conversations/{convs[1].id}")
    page.locator("#inbox-chat .bubble").first.wait_for()
    assert not page.locator("#inbox-list").is_visible()
    page.get_by_role("link", name="Quay lại danh sách hội thoại").click()
    page.locator(".inbox-row").first.wait_for()
    assert not page.locator("#inbox-chat").is_visible()
    # The bottom bar keeps five buttons, with the short name "Việc" for the work inbox.
    expect(page.locator("nav.nav a:visible")).to_have_count(5)


def test_dangerous_action_asks_in_a_dialog_and_cancel_keeps_data(ui, shop):
    owner, channel, _ = shop
    page = ui(owner)
    page.goto(page.base + "#/channels")
    page.get_by_text("Thao tác nguy hiểm").first.click()
    page.get_by_role("button", name="Xóa kênh").first.click()
    dialog = page.locator("dialog.dialog")
    dialog.wait_for()
    assert "Xóa kênh" in dialog.inner_text()
    # The safe choice has the focus, so a stray Enter cancels.
    assert page.evaluate("document.activeElement.textContent") == "Hủy"
    page.keyboard.press("Enter")
    dialog.wait_for(state="detached")
    channel.refresh_from_db()
    assert channel.pk


def test_staff_get_a_short_menu(ui, shop):
    owner, _, _ = shop
    staff = UserFactory(tenant=owner.tenant, role="staff")
    page = ui(staff)
    nav = page.locator("nav.nav").inner_text()
    assert "Việc cần làm" in nav and "Hội thoại" in nav
    assert "Kênh Zalo" not in nav and "Thống kê" not in nav


def test_admin_grants_a_channel_and_staff_then_sees_its_conversations(ui, shop):
    from apps.accounts.models import ChannelMember

    owner, channel, _ = shop
    staff = UserFactory(tenant=owner.tenant, role="staff")
    inbox = ui(staff)
    inbox.goto(inbox.base + "#/conversations")
    inbox.get_by_text("Chưa có hội thoại nào thuộc kênh bạn được xem").wait_for()

    page = ui(owner)
    page.goto(page.base + "#/settings/staff")
    access = page.locator("fieldset.channel-access")
    access.wait_for()
    assert access.count() == 1  # the owner sees everything, so gets no list
    assert "Chưa được cấp kênh nào" in access.inner_text()
    access.get_by_label(channel.name, exact=True).check()
    page.get_by_text("Đã cập nhật kênh được xem.").wait_for()
    assert ChannelMember.objects.filter(user=staff, channel=channel).exists()

    inbox.reload()
    inbox.locator("#inbox-results .inbox-rows").wait_for()
    assert page.js_errors == [] and inbox.js_errors == []
