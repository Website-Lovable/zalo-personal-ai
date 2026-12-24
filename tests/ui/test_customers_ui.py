"""V6.0 phase 3 admin UI: Khách để lại số, Nhóm liên hệ, Thư viện AI, Tìm kiếm, Giá trị."""

import io
import re

import pytest
from django.utils import timezone
from PIL import Image

from apps.design.models import DesignImage
from apps.integrations.crs.models import CRSLead
from apps.music.models import Song
from tests.factories import (
    ChannelFactory,
    ContactFactory,
    ContactGroupFactory,
    ConversationFactory,
    MessageFactory,
    UserFactory,
)

expect = pytest.importorskip("playwright.sync_api").expect

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def crm():
    """An owner with two customers, two leads, a picture, a song and a contact group;
    plus another tenant whose data must never show."""
    owner = UserFactory(role="owner")
    channel = ChannelFactory(tenant=owner.tenant, channel_type="zalo_personal", status="active")
    lan = ConversationFactory(contact=ContactFactory(channel=channel, display_name="Chị Lan"))
    hung = ConversationFactory(contact=ContactFactory(channel=channel, display_name="Anh Hùng"))
    MessageFactory(conversation=lan, content="Cho em hỏi học phí khóa AI doanh nghiệp")
    MessageFactory(conversation=hung, content="Số anh là 0987 654 321 nhé")
    now = timezone.now()
    CRSLead.objects.create(
        tenant=owner.tenant,
        conversation=lan,
        contact=lan.contact,
        channel=channel,
        phone="0912345678",
        full_name="Nguyễn Thị Lan",
        need_group="Khóa AI doanh nghiệp",
        call_now=True,
        source="Zalo cá nhân",
        captured_at=now,
        status="sent",
        action="created",
    )
    CRSLead.objects.create(
        tenant=owner.tenant,
        conversation=hung,
        contact=hung.contact,
        channel=channel,
        phone="0987654321",
        full_name="Trần Văn Hùng",
        source="Zalo cá nhân",
        captured_at=now,
        status="held",
        last_error="crs_disabled",
    )
    buf = io.BytesIO()
    Image.new("RGB", (120, 150), (200, 60, 90)).save(buf, "JPEG")
    jpeg = buf.getvalue()
    DesignImage.objects.create(
        tenant=owner.tenant,
        conversation=lan,
        kind="card",
        title="Thiệp 20/11",
        status="sent",
        image=jpeg,
    )
    Song.objects.create(
        tenant=owner.tenant,
        conversation=lan,
        title="Ru con",
        lyrics="À ơi con ngủ cho ngoan",
        status="sent",
    )
    group = ContactGroupFactory(tenant=owner.tenant, name="Học viên khóa AI")
    group.contacts.add(lan.contact)

    other = UserFactory(role="owner")
    other_channel = ChannelFactory(tenant=other.tenant)
    other_conv = ConversationFactory(
        contact=ContactFactory(channel=other_channel, display_name="Khách Tenant Khác")
    )
    MessageFactory(conversation=other_conv, content="học phí bên kia")
    return owner, group, lan


ROUTES = [
    "#/leads",
    "#/leads?tab=held",
    "#/library",
    "#/library?tab=songs",
    "#/search",
    "#/contacts?tab=groups",
]


def test_new_pages_open_without_script_errors(ui, crm):
    owner, group, _ = crm
    page = ui(owner)
    for route in ROUTES + [f"#/contact-groups/{group.id}"]:
        page.goto(page.base + route)
        page.wait_for_selector("main")
        page.wait_for_timeout(250)
    assert page.js_errors == []


def test_leads_page_filters_and_shows_details(ui, crm):
    owner, _, lan = crm
    page = ui(owner)
    page.goto(page.base + "#/leads")
    page.get_by_text("Nguyễn Thị Lan").wait_for()
    text = page.locator("main").inner_text()
    assert "Trần Văn Hùng" in text and "📞 Gọi ngay" in text and "Đã chuyển" in text
    page.get_by_role("button", name="Giữ lại (1)").click()
    page.wait_for_url("**#/leads?tab=held")
    expect(page.locator("details.lead")).to_have_count(1)
    page.locator("details.lead summary").click()
    detail = page.locator(".lead-detail")
    expect(detail).to_contain_text("Chưa nối phần mềm quản lý khách")
    expect(detail.get_by_role("link", name="Gọi 0987654321")).to_have_attribute(
        "href", "tel:0987654321"
    )
    expect(detail.get_by_role("button", name="Chuyển lại")).to_be_visible()


def test_global_search_finds_messages_leads_and_groups_of_own_tenant(ui, crm):
    owner, _, lan = crm
    page = ui(owner)
    page.keyboard.press("/")  # shortcut opens the search page
    page.wait_for_url("**#/search")
    page.fill("#global-search", "học phí")
    page.locator(".snippet mark").first.wait_for()
    text = page.locator("main").inner_text()
    assert "Chị Lan" in text and "Khách Tenant Khác" not in text
    page.fill("#global-search", "654 321")
    page.get_by_text("Khách để lại số (1)").wait_for()
    page.fill("#global-search", "khóa AI")
    page.get_by_text("Nhóm (1)").wait_for()
    page.get_by_role("link", name="Nhóm liên hệ").first.wait_for()
    assert page.js_errors == []


def test_library_shows_the_picture_and_song(ui, crm):
    owner, _, _ = crm
    page = ui(owner)
    page.goto(page.base + "#/library")
    img = page.locator("img.thumb")
    img.wait_for()
    expect(img).to_have_attribute("src", re.compile(r"^blob:"))
    page.locator(".tile").click()
    dialog = page.locator("dialog.dialog")
    expect(dialog).to_contain_text("Thiệp 20/11")
    expect(dialog.get_by_role("link", name="Tải ảnh")).to_be_visible()
    page.keyboard.press("Escape")
    page.goto(page.base + "#/library?tab=songs")
    page.get_by_text("🎵 Ru con").click()
    expect(page.locator("main")).to_contain_text("À ơi con ngủ cho ngoan")
    expect(page.locator("main")).to_contain_text("Chưa có bản thu")
    assert page.js_errors == []


def test_contact_group_add_and_remove_members(ui, crm):
    owner, group, lan = crm
    page = ui(owner)
    page.goto(page.base + "#/contacts?tab=groups")
    page.get_by_text("Học viên khóa AI").click()
    page.get_by_text("Thành viên (1)").wait_for()
    page.fill("input[aria-label='Tìm liên hệ để thêm']", "Hùng")
    page.get_by_role("button", name="+ Thêm").click()
    page.get_by_text("Thành viên (2)").wait_for()
    assert group.contacts.count() == 2
    page.get_by_role("button", name="Bỏ khỏi nhóm").first.click()
    page.get_by_text("Thành viên (1)").wait_for()
    # The contact page shows the group with a tick box.
    page.goto(page.base + f"#/contacts/{lan.contact.id}")
    page.get_by_text("Quản lý nhóm ›").wait_for()
    assert page.js_errors == []


def test_value_card_on_home_and_phone_layout(ui, crm):
    owner, _, _ = crm
    page = ui(owner, mobile=True)
    card = page.locator(".value-card")
    expect(card).to_contain_text("khách để lại số điện thoại")
    expect(card).to_contain_text("Email báo cáo tuần")
    # Nothing on the leads page is wider than the phone screen.
    page.goto(page.base + "#/leads")
    page.get_by_text("Nguyễn Thị Lan").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    assert page.js_errors == []


def test_viewer_does_not_see_leads(ui, crm):
    owner, _, _ = crm
    viewer = UserFactory(tenant=owner.tenant, role="viewer")
    page = ui(viewer)
    assert "Khách để lại số" not in page.locator("nav.nav").inner_text()
