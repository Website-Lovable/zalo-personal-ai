"""Bộ não V5.18 (anh Sơn 16/12/2026): trao quà thẳng vào Zalo riêng kèm file, nhịp người thật,
Zalo chặn người lạ thì mới mời kết bạn, tin chào nhắc người đưa trợ lý vào nhóm, cảm ơn thì
thả tim + chốt một câu rồi khép lại - trừ khi khách hỏi sang tư vấn."""

import pytest
from django.core.files.base import ContentFile
from django.utils import timezone

from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter
from apps.gifts import closing, keywords, services
from apps.gifts.files import file_name_for, gift_bytes
from apps.gifts.models import GiftItem, GiftPost, GiftPostItem, GiftRequest
from apps.groups.models import GroupMessage, GroupStatus, ZaloGroup
from tests.factories import ChannelFactory

pytestmark = pytest.mark.django_db


def _group(**kwargs):
    channel = kwargs.pop("channel", None) or ChannelFactory(channel_type="zalo_personal")
    defaults = {
        "tenant": channel.tenant,
        "channel": channel,
        "zalo_group_id": "g-b2b",
        "name": "CSKH ZALO B2B",
        "status": GroupStatus.ACTIVE,
        "auto_send": True,
        "assistant_name": "AI SoNai",
        "owner_title": "GĐKD Học Viện AI",
        "owner_display": "Anh Sơn",
    }
    defaults.update(kwargs)
    return ZaloGroup.objects.create(**defaults)


def _sent_post(group, *, with_file=True):
    gift = GiftItem.objects.create(
        tenant=group.tenant,
        code="#B-015",
        title="Bảng ROI 1 trang trước khi chốt ngân sách AI 2027",
        department="Ban giám đốc",
        file_url="https://drive.google.com/file/d/1abcdefghijklmnopqrstuvwxyz/view",
        approved=True,
    )
    if with_file:
        gift.file.save("qua.html", ContentFile(b"<html>qua B-015</html>"), save=True)
    post = GiftPost.objects.create(
        tenant=group.tenant,
        week_start=timezone.localdate(),
        slot=GiftPost.Slot.TUE,
        approval_token="tok-v518",
        status=GiftPost.Status.SENT,
        sent_at=timezone.now(),
    )
    item = GiftPostItem.objects.create(
        tenant=group.tenant, post=post, gift=gift, department="Ban giám đốc", post_text="bài quà"
    )
    return post, item


def _inbound(group, text="QUÀ", msg_id="m1", uid="u9", name="Chị Hoa"):
    return GroupMessage.objects.create(
        tenant=group.tenant,
        group=group,
        direction=GroupMessage.Direction.INBOUND,
        zalo_msg_id=msg_id,
        from_zalo_uid=uid,
        from_name=name,
        text=text,
        idempotency_key=f"t:{group.pk}:{msg_id}",
        zalo_timestamp=timezone.now(),
    )


def _group_event(group, text, msg_id, uid="u9", name="Chị Hoa"):
    from apps.channels.providers.base import ChannelEvent, InboundMessage

    message = InboundMessage(
        message_id=msg_id,
        sender_id=uid,
        sender_name=name,
        text=text,
        message_type="text",
        raw={"group_id": group.zalo_group_id, "mentions_me": True},
    )
    return ChannelEvent(
        kind="group_message",
        event_name="group_message",
        dedupe_key=f"group:{group.zalo_group_id}:{msg_id}",
        user_id=group.zalo_group_id,
        message=message,
    )


# --- V5.18-1, V5.18-4: quà sang thẳng Zalo riêng, kèm chính file ------------------------


def test_the_gift_goes_straight_to_the_private_chat_with_the_file_attached():
    FakePersonalAdapter.reset()
    group = _group()
    _sent_post(group)
    message = _inbound(group)
    request = services.record_request(group, message)

    from apps.gifts.tasks import serve_gift_request

    serve_gift_request(request.pk, message.pk)

    request.refresh_from_db()
    assert request.status == GiftRequest.Status.DELIVERED
    assert request.note == ""  # rỗng = file đi trót lọt, không phải rơi về link
    private = FakePersonalAdapter.sent[-1][2]
    assert "File em vừa gửi ở trên" in private
    assert request.gift.file_url not in private  # không dán link lạ khi đã gửi file
    assert FakePersonalAdapter.files, "phải gửi kèm chính file quà"
    _, _thread, data, filename = FakePersonalAdapter.files[-1]
    assert filename == "QUA B-015 Bang ROI 1 trang truoc khi chot ngan sach AI 2027.html"
    assert b"B-015" in data
    # Rồi mới reply trong nhóm, báo khách mở Zalo riêng ra xem.
    group_reply = FakePersonalAdapter.group_sent[-1][2]
    assert "Zalo riêng" in group_reply and "kiểm tra" in group_reply
    assert group_reply.startswith("@Chị Hoa ")  # @ ở đầu, trong thân tin gọi "anh chị"
    assert "Zalo riêng của anh chị" in group_reply
    assert request.gift.file_url not in group_reply
    assert request.confirmed_at is not None


def test_a_gift_without_a_stored_file_still_goes_out_as_a_link():
    FakePersonalAdapter.reset()
    group = _group()
    _sent_post(group, with_file=False)
    message = _inbound(group, msg_id="m2")
    request = services.record_request(group, message)

    assert services.deliver_gift(request, "u9") is True
    assert request.gift.file_url in FakePersonalAdapter.sent[-1][2]
    assert FakePersonalAdapter.files == []


def test_the_file_name_says_which_gift_it_is():
    group = _group()
    _, item = _sent_post(group)
    name = file_name_for(item.gift)
    assert name.startswith("QUA B-015 ")
    assert name.endswith(".html")
    assert gift_bytes(item.gift)[0] == b"<html>qua B-015</html>"


# --- V5.18-2: nhịp người thật ----------------------------------------------------------


def test_the_gift_is_never_handed_over_the_same_second():
    group = _group()
    _sent_post(group)
    request = services.record_request(group, _inbound(group, msg_id="m3"))
    waits = {services.serve_wait_seconds(request) for _ in range(5)}
    assert min(waits) >= 5, waits  # không bao giờ gửi tức thì
    assert max(waits) <= 90, waits


# --- V5.18-3: chỉ mời kết bạn khi Zalo khách chặn tin người lạ --------------------------


def test_a_zalo_that_blocks_strangers_gets_the_friend_invite_in_the_group():
    FakePersonalAdapter.reset()
    group = _group()
    _sent_post(group)
    message = _inbound(group, msg_id="m4")
    request = services.record_request(group, message)
    FakePersonalAdapter.fail_next("error")  # gửi riêng không sang được

    from apps.gifts.tasks import serve_gift_request

    serve_gift_request(request.pk, message.pk)

    request.refresh_from_db()
    assert request.status == GiftRequest.Status.INVITED
    invite = FakePersonalAdapter.group_sent[-1][2]
    assert "chặn tin nhắn từ người lạ" in invite and "kết bạn" in invite


# --- V5.18-5: tin chào nhắc đúng người đã đưa trợ lý vào nhóm ---------------------------


def test_the_intro_names_and_mentions_whoever_added_the_assistant():
    FakePersonalAdapter.reset()
    group = _group(added_by_uid="u-son", added_by_name="Nguyễn Thế Sơn")
    services.introduce_group(group)
    sent = FakePersonalAdapter.group_sent[-1][2]
    assert "được @Nguyễn Thế Sơn tạo ra và đưa vào trực nhóm" in sent
    assert {"uid": "u-son", "name": "Nguyễn Thế Sơn"} in FakePersonalAdapter.group_mentions[-1]
    assert "9h sáng thứ Ba, thứ Năm và thứ Bảy" in sent
    assert "DỪNG" in sent


def test_the_intro_falls_back_to_the_owner_when_nobody_is_known():
    FakePersonalAdapter.reset()
    group = _group(zalo_group_id="g-2")
    services.introduce_group(group)
    sent = FakePersonalAdapter.group_sent[-1][2]
    assert "được Anh Sơn GĐKD Học Viện AI tạo ra và đưa vào trực nhóm" in sent
    assert FakePersonalAdapter.group_mentions[-1] == []


def test_being_added_to_a_group_remembers_who_did_it_without_turning_it_on():
    from apps.groups.tasks import remember_group_added

    channel = ChannelFactory(channel_type="zalo_personal")
    remember_group_added(channel.pk, "g-new", "Nhóm mới", "u-son", "Nguyễn Thế Sơn")
    group = ZaloGroup.objects.get(zalo_group_id="g-new")
    assert group.added_by_name == "Nguyễn Thế Sơn"
    assert group.auto_send is False  # nhóm vẫn tắt tới khi chủ bật
    assert group.introduced_at is None


# --- V5.18-6, V5.18-7: cảm ơn thì thả tim + chốt, hỏi tư vấn thì tư vấn tiếp -------------


def _delivered(group, uid="u9"):
    post, item = _sent_post(group)
    return GiftRequest.objects.create(
        tenant=group.tenant,
        group=group,
        post=post,
        item=item,
        gift=item.gift,
        zalo_uid=uid,
        member_name="Chị Hoa",
        status=GiftRequest.Status.DELIVERED,
        delivered_at=timezone.now(),
    )


def _conversation(group, uid="u9"):
    from tests.factories import ContactFactory, ConversationFactory

    contact = ContactFactory(channel=group.channel, zalo_user_id=uid, tenant=group.tenant)
    return ConversationFactory(contact=contact, tenant=group.tenant)


def test_a_thank_you_gets_a_heart_and_one_closing_line(django_capture_on_commit_callbacks):
    FakePersonalAdapter.reset()
    group = _group()
    request = _delivered(group)
    conversation = _conversation(group)
    from tests.factories import MessageFactory

    message = MessageFactory(conversation=conversation, content="Cảm ơn em nhiều nhé")

    with django_capture_on_commit_callbacks(execute=True):
        assert closing.handle_thanks(message, conversation) is True

    request.refresh_from_db()
    assert request.closed_at is not None
    assert FakePersonalAdapter.reactions, "phải thả tim vào tin cảm ơn"
    assert FakePersonalAdapter.reactions[-1][-1] == services.HEART_ICON
    assert "luôn ở đây" in FakePersonalAdapter.sent[-1][2]


def test_a_question_about_courses_is_not_closed_but_answered(
    django_capture_on_commit_callbacks,
):
    group = _group()
    _delivered(group)
    conversation = _conversation(group)
    from tests.factories import MessageFactory

    message = MessageFactory(
        conversation=conversation, content="Cảm ơn em, bên mình có khóa học AI cho sales không"
    )
    assert closing.handle_thanks(message, conversation) is False
    assert keywords.asks_about_services(message.content) is True


def test_thanking_again_after_the_close_only_gets_a_heart(django_capture_on_commit_callbacks):
    FakePersonalAdapter.reset()
    group = _group()
    request = _delivered(group)
    request.closed_at = timezone.now()
    request.save(update_fields=["closed_at"])
    conversation = _conversation(group)
    from tests.factories import MessageFactory

    message = MessageFactory(conversation=conversation, content="cám ơn em")
    with django_capture_on_commit_callbacks(execute=True):
        assert closing.handle_thanks(message, conversation) is True
    assert FakePersonalAdapter.reactions
    assert FakePersonalAdapter.sent == []  # không nói thêm câu nào nữa


def test_a_thank_you_from_someone_who_never_got_a_gift_is_left_to_the_ai():
    group = _group()
    conversation = _conversation(group, uid="u-khac")
    from tests.factories import MessageFactory

    message = MessageFactory(conversation=conversation, content="cảm ơn em nhé")
    assert closing.handle_thanks(message, conversation) is False


# --- lấy file quà từ Drive (đường chạy thật, không gọi ra mạng) -------------------------


def _drive_stub(monkeypatch, handler):
    """Thay đường ra mạng bằng một máy chủ giả, nhưng vẫn chạy đúng mã tải thật.

    Phải chạy đúng mã đó: bản đầu dùng nhầm thư viện ``requests`` (dự án chỉ cài ``httpx``),
    CI vẫn xanh vì test tắt hẳn đường tải, mà trên máy thật thì chết ngay (PC-02 17/12/2026).
    """
    import contextlib

    import httpx

    @contextlib.contextmanager
    def stream(method, url, **kwargs):
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            with client.stream(method, url) as response:
                yield response

    monkeypatch.setattr(httpx, "stream", stream)


def test_the_gift_file_is_fetched_from_drive_once_and_then_kept(monkeypatch, settings):
    import httpx

    settings.GIFT_FILE_FETCH_FROM_DRIVE = True
    group = _group()
    _, item = _sent_post(group, with_file=False)
    asked = []

    def handler(request):
        asked.append(str(request.url))
        return httpx.Response(200, content=b"<html>B-015 tai tu drive</html>")

    _drive_stub(monkeypatch, handler)
    data, name = gift_bytes(item.gift)
    assert data == b"<html>B-015 tai tu drive</html>"
    assert name.endswith(".html")
    assert "1abcdefghijklmnopqrstuvwxyz" in asked[0]  # mã tách từ chính link quà

    # Lần sau dùng bản đã lưu, không ra Drive nữa.
    item.gift.refresh_from_db()
    asked.clear()
    assert gift_bytes(item.gift)[0] == b"<html>B-015 tai tu drive</html>"
    assert asked == []


def test_a_gift_not_shared_with_anyone_with_link_is_not_sent_as_a_broken_file(
    monkeypatch, settings
):
    import httpx

    settings.GIFT_FILE_FETCH_FROM_DRIVE = True
    group = _group()
    _, item = _sent_post(group, with_file=False)

    def handler(request):
        return httpx.Response(200, content=b"<html>...accounts.google.com/ServiceLogin...</html>")

    _drive_stub(monkeypatch, handler)
    assert gift_bytes(item.gift) is None


# --- V5.19: file thật, không rơi về link; không im lặng khi chưa có quà ------------------


def test_the_file_goes_first_so_a_failure_never_leaves_two_messages(monkeypatch):
    """17/12: khách nhận một tin hứa "file ở ngay dưới đây" rồi một tin link Drive."""
    FakePersonalAdapter.reset()
    group = _group()
    _sent_post(group)
    message = _inbound(group, msg_id="m-file")
    request = services.record_request(group, message)
    monkeypatch.setattr(FakePersonalAdapter, "send_file", lambda *args, **kwargs: "", raising=False)

    assert services.deliver_gift(request, "u9") is True

    private = [text for _, _, text in FakePersonalAdapter.sent]
    assert len(private) == 1, private  # đúng MỘT tin, không hứa file rồi gửi link
    assert request.gift.file_url in private[0]
    assert "File em vừa gửi ở trên" not in private[0]
    request.refresh_from_db()
    assert "link thay thế" in request.note


def test_the_reason_a_gift_failed_is_not_wiped_by_the_group_reply(monkeypatch):
    """17/12: ô ghi chú bị xoá trắng 1 giây sau khi lỗi, nên không còn dấu vết để lần ra."""
    FakePersonalAdapter.reset()
    group = _group()
    _sent_post(group)
    message = _inbound(group, msg_id="m-note")
    request = services.record_request(group, message)
    monkeypatch.setattr(FakePersonalAdapter, "send_file", lambda *args, **kwargs: "", raising=False)

    assert services.deliver_gift(request, "u9") is True
    assert services.confirm_in_group(request, message) is True

    request.refresh_from_db()
    assert request.confirmed_at is not None
    assert "link thay thế" in request.note  # lý do còn nguyên sau khi reply trong nhóm


def test_asking_when_no_gift_is_open_gets_one_short_answer(
    monkeypatch, django_capture_on_commit_callbacks
):
    from apps.groups import inbound as group_inbound
    from apps.groups import tasks as group_tasks

    FakePersonalAdapter.reset()
    group = _group()
    drafted = []
    monkeypatch.setattr(group_tasks.generate_group_reply_draft, "delay", drafted.append)

    with django_capture_on_commit_callbacks(execute=True):
        handled = group_inbound.handle_group_message(
            group.channel, _group_event(group, "@AI SoNai QUÀ", "nq1")
        )

    assert handled is True
    assert drafted == []  # không để AI trả lời lúng túng
    reply = FakePersonalAdapter.group_sent[-1][2]
    assert "chưa có món quà nào đang mở" in reply
    assert "thứ Ba, thứ Năm và thứ Bảy" in reply


def test_asking_twice_for_the_same_gift_is_answered_once(
    monkeypatch, django_capture_on_commit_callbacks
):
    from apps.groups import inbound as group_inbound
    from apps.groups import tasks as group_tasks

    FakePersonalAdapter.reset()
    group = _group()
    _sent_post(group)
    monkeypatch.setattr(group_tasks.generate_group_reply_draft, "delay", lambda *a: None)
    first = services.record_request(group, _inbound(group, msg_id="m-a"))
    first.status = GiftRequest.Status.DELIVERED
    first.save(update_fields=["status"])

    with django_capture_on_commit_callbacks(execute=True):
        group_inbound.handle_group_message(group.channel, _group_event(group, "QUÀ", "again1"))
    assert "em gửi vào Zalo riêng của anh chị rồi" in FakePersonalAdapter.group_sent[-1][2]

    before = len(FakePersonalAdapter.group_sent)
    with django_capture_on_commit_callbacks(execute=True):
        group_inbound.handle_group_message(group.channel, _group_event(group, "QUÀ", "again2"))
    assert len(FakePersonalAdapter.group_sent) == before  # nhắc hai lần thành phiền
