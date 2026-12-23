"""V5.20 (23/12/2026): một lượt quà bị lỡ không được trôi qua trong im lặng.

Thứ Bảy 19/12 máy tắt cả ngày nên lượt ra mắt không chạy và không ai được báo; sáng thứ Hai
beat chạy bù lịch thứ Bảy lúc 08:06 và bốc nhầm bài của tuần sau.
"""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.channels.providers.personal_unofficial.fake import FakePersonalAdapter
from apps.gifts import services, tasks
from apps.gifts.models import GiftPost

from .test_programme import _approved_post, _group, _pin_slot_day

pytestmark = pytest.mark.django_db


def _catch_notices(monkeypatch):
    notices = []
    monkeypatch.setattr(tasks.services, "notify_owner", lambda tenant, text: notices.append(text))
    monkeypatch.setattr(services, "notify_owner", lambda tenant, text: notices.append(text))
    return notices


# --- V5.20-1: chỉ đăng đúng ngày của ô đó ---------------------------------------------


def test_a_slot_called_on_the_wrong_day_posts_nothing_and_keeps_the_gift(monkeypatch):
    """Sự việc 21/12: beat chạy bù lịch thứ Bảy vào sáng thứ Hai và đăng nhầm bài tuần sau."""
    FakePersonalAdapter.reset()
    group = _group()
    post = _approved_post(group, slot=GiftPost.Slot.SAT)
    notices = _catch_notices(monkeypatch)

    monday = timezone.localtime().replace(
        year=post.week_start.year,
        month=post.week_start.month,
        day=post.week_start.day,
        hour=8,
        minute=6,
    )
    monkeypatch.setattr(tasks.timezone, "localtime", lambda *a, **k: monday)
    tasks.post_gift_slot(GiftPost.Slot.SAT)

    post.refresh_from_db()
    assert post.status == GiftPost.Status.APPROVED, "bài phải giữ nguyên để đăng đúng ngày của nó"
    assert post.sent_at is None
    assert FakePersonalAdapter.group_sent == [], "không một tin nào được bay vào nhóm"
    assert notices and "nhầm lượt quà" in notices[0]


def test_the_right_day_still_posts_as_normal(monkeypatch):
    FakePersonalAdapter.reset()
    group = _group()
    group.is_test = True
    group.save(update_fields=["is_test"])
    post = _approved_post(group, slot=GiftPost.Slot.SAT)
    _pin_slot_day(monkeypatch, post)

    tasks.post_gift_slot(GiftPost.Slot.SAT)

    post.refresh_from_db()
    assert post.status == GiftPost.Status.SENT
    assert post.sent_at is not None


def test_each_slot_knows_its_own_weekday():
    """Thứ Ba / thứ Năm / thứ Bảy, đếm từ thứ Hai = 0."""
    assert tasks.SLOT_WEEKDAY == {
        GiftPost.Slot.TUE: 1,
        GiftPost.Slot.THU: 3,
        GiftPost.Slot.SAT: 5,
    }
    group = _group()
    post = _approved_post(group, slot=GiftPost.Slot.SAT)
    assert tasks.slot_date(post) == post.week_start + timedelta(days=5)
    assert tasks.slot_date(post).weekday() == 5


# --- V5.20-2: mỗi sáng rà lượt đã qua ngày mà chưa đăng --------------------------------


def test_a_missed_slot_is_marked_skipped_and_the_owner_is_told(monkeypatch):
    """19/12: bài vẫn "đã duyệt", ô lý do RỖNG, không ai được báo. Không được phép lặp lại."""
    group = _group()
    last_week = services.week_start(timezone.localdate()) - timedelta(days=7)
    post = _approved_post(group, slot=GiftPost.Slot.SAT, week=last_week)
    assert post.status == GiftPost.Status.APPROVED
    notices = _catch_notices(monkeypatch)

    tasks.sweep_missed_slots()

    post.refresh_from_db()
    assert post.status == GiftPost.Status.SKIPPED
    assert "không chạy được lúc 9h" in post.skip_reason
    told = [n for n in notices if f"{tasks.slot_date(post):%d/%m}" in n]
    assert told, "phải báo chủ và nói rõ lượt ngày nào"
    assert "KHÔNG đăng được" in told[0]


def test_a_slot_still_to_come_is_left_alone(monkeypatch):
    group = _group()
    next_week = services.week_start(timezone.localdate()) + timedelta(days=7)
    post = _approved_post(group, slot=GiftPost.Slot.SAT, week=next_week)
    notices = _catch_notices(monkeypatch)

    tasks.sweep_missed_slots()

    post.refresh_from_db()
    assert post.status == GiftPost.Status.APPROVED
    assert notices == []


def test_a_slot_the_owner_never_approved_says_so(monkeypatch):
    group = _group()
    last_week = services.week_start(timezone.localdate()) - timedelta(days=7)
    post = _approved_post(group, slot=GiftPost.Slot.SAT, week=last_week)
    post.status = GiftPost.Status.DRAFT
    post.save(update_fields=["status"])
    notices = _catch_notices(monkeypatch)

    tasks.sweep_missed_slots()

    post.refresh_from_db()
    assert post.status == GiftPost.Status.SKIPPED
    assert "chưa được anh bấm duyệt" in post.skip_reason
    assert notices


def test_a_slot_already_sent_or_skipped_is_not_touched_again(monkeypatch):
    group = _group()
    last_week = services.week_start(timezone.localdate()) - timedelta(days=7)
    post = _approved_post(group, slot=GiftPost.Slot.SAT, week=last_week)
    GiftPost.objects.filter(week_start=last_week).update(
        status=GiftPost.Status.SENT, sent_at=timezone.now()
    )
    notices = _catch_notices(monkeypatch)

    tasks.sweep_missed_slots()

    post.refresh_from_db()
    assert post.status == GiftPost.Status.SENT
    assert notices == []
