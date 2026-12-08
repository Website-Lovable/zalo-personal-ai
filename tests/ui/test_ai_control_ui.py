"""V6.0 phase 2 admin UI ("Điều khiển AI"): Trợ lý AI in 5 tabs, AI skills, Thử AI,
"Vì sao?" on AI messages, internal notes, Operator skill caps."""

import pytest
from django.utils import timezone

from apps.ai_engine.models import AIReplyLog, AISkillSetting
from apps.contacts.models import Contact
from apps.conversations.models import ConversationNote
from tests.factories import (
    ChannelFactory,
    ContactFactory,
    ConversationFactory,
    MessageFactory,
    UserFactory,
)

expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.django_db(transaction=True)

TABS = ["profile", "voice", "knowledge", "skills", "try"]


@pytest.fixture
def shop():
    owner = UserFactory(role="owner")
    channel = ChannelFactory(tenant=owner.tenant, channel_type="zalo_personal", status="active")
    contact = ContactFactory(channel=channel, display_name="Khách Hỏi")
    conv = ConversationFactory(contact=contact, last_message_at=timezone.now())
    asked = MessageFactory(conversation=conv, content="Chào anh")
    answer = MessageFactory(
        conversation=conv, direction="outbound", content="Dạ em chào anh ạ", is_ai_generated=True
    )
    AIReplyLog.objects.create(
        tenant=owner.tenant,
        conversation=conv,
        inbound_message=asked,
        outcome=AIReplyLog.Outcome.SENT,
        decision="auto_reply",
        reasons=["contact_default", "human_delay"],
        confidence=0.9,
        draft=answer.content,
        output_message=answer,
    )
    return owner, channel, conv


def test_every_ai_tab_opens_without_script_errors(ui, shop):
    owner, _, _ = shop
    page = ui(owner)
    for tab in TABS:
        page.goto(page.base + "#/settings/ai" + ("" if tab == "profile" else "?tab=" + tab))
        expect(page.locator(f".tabs [data-tab={tab}]")).to_have_attribute("aria-pressed", "true")
        page.wait_for_timeout(200)
    assert page.js_errors == []


def test_tabs_work_on_a_phone(ui, shop):
    owner, _, _ = shop
    page = ui(owner, mobile=True)
    page.goto(page.base + "#/settings/ai")
    page.get_by_role("tab", name="Kỹ năng AI").click()
    page.wait_for_url("**#/settings/ai?tab=skills")
    expect(page.locator(".skill-card")).to_have_count(7)
    assert page.js_errors == []


def test_owner_switches_a_skill_off_and_sets_a_limit(ui, shop):
    owner, _, _ = shop
    page = ui(owner)
    page.goto(page.base + "#/settings/ai?tab=skills")
    card = page.locator(".skill-card[data-skill=web_search]")
    card.wait_for()
    card.locator("#skill_web_search").uncheck()
    expect(page.locator(".skill-card[data-skill=web_search] .chip")).to_have_text("Đã tắt")
    page.fill("#limit_design", "12")
    # Wait for the saved answer, not just the typed value, before reading the database.
    with page.expect_response(lambda r: "/api/ai/skills/" in r.url and r.request.method == "PATCH"):
        page.locator(".skill-card[data-skill=design] button").click()
    expect(page.locator("#limit_design")).to_have_value("12")
    assert not AISkillSetting.objects.get(tenant=owner.tenant, skill="web_search").enabled
    assert AISkillSetting.objects.get(tenant=owner.tenant, skill="design").monthly_limit == 12


def test_admin_sees_skills_read_only(ui, shop):
    owner, _, _ = shop
    admin = UserFactory(tenant=owner.tenant, role="admin")
    page = ui(admin)
    page.goto(page.base + "#/settings/ai?tab=skills")
    page.locator(".skill-card").first.wait_for()
    expect(page.locator("#skill_vision")).to_be_disabled()
    expect(page.get_by_text("Chỉ chủ tài khoản bật/tắt")).to_be_visible()


def test_try_ai_answers_and_stores_nothing(ui, shop):
    owner, _, _ = shop
    page = ui(owner)
    before = Contact.objects.count()
    page.goto(page.base + "#/settings/ai?tab=try")
    page.fill("#try_text", "Bên mình có khóa học AI không ạ?")
    page.get_by_role("button", name="Hỏi thử").click()
    result = page.locator("#try_result")
    result.wait_for()
    assert "không lưu, không gửi" in result.inner_text()
    expect(result.locator(".bubble.out")).not_to_be_empty()
    assert Contact.objects.count() == before
    assert page.js_errors == []


def test_why_explains_an_ai_message(ui, shop):
    owner, _, conv = shop
    page = ui(owner)
    page.goto(page.base + f"#/conversations/{conv.id}")
    page.get_by_role("button", name="Vì sao AI trả lời tin này").click()
    dialog = page.locator("dialog.dialog")
    dialog.wait_for()
    text = dialog.inner_text()
    assert "Đã tự gửi" in text and "Tự trả lời" in text and "90%" in text
    assert "Áp dụng quyền trả lời đã đặt cho người này." in text


def test_internal_note_added_and_listed(ui, shop):
    owner, _, conv = shop
    page = ui(owner, mobile=True)
    page.goto(page.base + f"#/conversations/{conv.id}")
    page.locator(".notes-panel summary").click()
    page.get_by_label("Ghi chú nội bộ mới").fill("Khách hẹn gọi lại thứ 2")
    page.get_by_role("button", name="Thêm ghi chú").click()
    expect(page.locator(".notes-panel .note-body")).to_have_text("Khách hẹn gọi lại thứ 2")
    expect(page.locator(".notes-panel summary")).to_have_text("Ghi chú nội bộ (1)")
    assert ConversationNote.objects.filter(conversation=conv).count() == 1


def test_operator_sets_a_cap_for_a_tenant(ui, shop):
    owner, _, _ = shop
    staff = UserFactory(role="owner", is_staff=True)
    page = ui(staff)
    page.goto(page.base + "#/operator")
    page.get_by_role("link", name="Kỹ năng AI của " + owner.tenant.name).click()
    page.wait_for_url(f"**#/operator/tenants/{owner.tenant.id}/skills")
    page.fill("#cap_music", "4")
    page.check("#block_video")
    for skill in ("music", "video"):
        with page.expect_response(lambda r: "/skills/" in r.url and r.request.method == "PATCH"):
            page.locator(f".skill-card[data-skill={skill}] button").click()
    expect(page.locator(".skill-card[data-skill=video] .chip")).to_have_text("Bị khóa")
    assert AISkillSetting.objects.get(tenant=owner.tenant, skill="music").operator_cap == 4
    assert AISkillSetting.objects.get(tenant=owner.tenant, skill="video").operator_disabled
    assert page.js_errors == []
