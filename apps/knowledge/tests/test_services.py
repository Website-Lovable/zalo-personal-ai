"""Đồng bộ kho, giới hạn theo gói, và đẩy tài liệu đã duyệt sang kho quà của chính khách."""

from __future__ import annotations

import pytest

from apps.ai_engine.knowledge import FetchError
from apps.knowledge import services
from apps.knowledge.models import KnowledgeDoc, KnowledgeSource, SourceKind
from apps.knowledge.readers import RawDoc

pytestmark = pytest.mark.django_db


@pytest.fixture
def source(tenant_a):
    return KnowledgeSource.objects.create(
        tenant=tenant_a,
        name="Blog khách",
        kind=SourceKind.RSS,
        url="https://khach.example/feed",
        department="Kinh doanh",
    )


def _reads(monkeypatch, docs):
    monkeypatch.setattr(services, "read_source", lambda kind, url: list(docs))


def test_sync_creates_docs_with_source_department(monkeypatch, source):
    _reads(monkeypatch, [RawDoc(title="Bài 1", url="https://khach.example/1", text="Nội dung")])
    result = services.sync_source(source)

    assert result == {"added": 1, "updated": 0, "skipped": 0}
    doc = KnowledgeDoc.objects.get(source=source)
    assert doc.tenant_id == source.tenant_id
    assert doc.department == "Kinh doanh"
    source.refresh_from_db()
    assert source.doc_count == 1
    assert source.last_error == ""
    assert source.last_synced_at is not None


def test_sync_twice_does_not_duplicate(monkeypatch, source):
    docs = [RawDoc(title="Bài 1", url="https://khach.example/1", text="Nội dung")]
    _reads(monkeypatch, docs)
    services.sync_source(source)
    result = services.sync_source(source)

    assert result == {"added": 0, "updated": 0, "skipped": 1}
    assert KnowledgeDoc.objects.filter(source=source).count() == 1


def test_sync_updates_doc_when_text_changed(monkeypatch, source):
    _reads(monkeypatch, [RawDoc(title="Bài 1", url="https://khach.example/1", text="Cũ")])
    services.sync_source(source)
    _reads(monkeypatch, [RawDoc(title="Bài 1", url="https://khach.example/1", text="Mới")])
    result = services.sync_source(source)

    assert result == {"added": 0, "updated": 1, "skipped": 0}
    assert KnowledgeDoc.objects.get(source=source).text == "Mới"


def test_sync_keeps_old_docs_when_source_breaks(monkeypatch, source):
    _reads(monkeypatch, [RawDoc(title="Bài 1", url="https://khach.example/1", text="Nội dung")])
    services.sync_source(source)

    def broken(kind, url):
        raise FetchError("trang trả lỗi 404")

    monkeypatch.setattr(services, "read_source", broken)
    with pytest.raises(services.KnowledgeError, match="404"):
        services.sync_source(source)

    # Kho cũ còn nguyên, lý do hỏng ghi lại cho khách sửa link.
    assert KnowledgeDoc.objects.filter(source=source).count() == 1
    source.refresh_from_db()
    assert "404" in source.last_error


def test_sync_tenant_keeps_going_when_one_source_breaks(monkeypatch, tenant_a, source):
    good = KnowledgeSource.objects.create(
        tenant=tenant_a, name="Blog 2", kind=SourceKind.WEB, url="https://khac.example/"
    )

    def read(kind, url):
        if url == source.url:
            raise FetchError("hỏng")
        return [RawDoc(title="Bài tốt", url=url, text="Nội dung")]

    monkeypatch.setattr(services, "read_source", read)
    totals = services.sync_tenant(tenant_a)

    assert totals["errors"] == 1
    assert totals["added"] == 1
    assert KnowledgeDoc.objects.filter(source=good).count() == 1


def test_sync_skips_upload_sources(monkeypatch, tenant_a):
    """Nguồn "tải file lên" không có gì để đọc tự động, và không được tính là lỗi."""
    KnowledgeSource.objects.create(tenant=tenant_a, name="File máy tôi", kind=SourceKind.UPLOAD)
    monkeypatch.setattr(services, "read_source", lambda kind, url: pytest.fail("không được gọi"))
    assert services.sync_tenant(tenant_a)["errors"] == 0


def test_base_plan_allows_one_source(tenant_a, source):
    tenant_a.subscription_tier = "basic"
    tenant_a.save(update_fields=["subscription_tier"])
    with pytest.raises(services.KnowledgeError, match="Base"):
        services.check_source_quota(tenant_a)


def test_pro_plan_allows_five_sources(tenant_a, source):
    tenant_a.subscription_tier = "pro"
    tenant_a.save(update_fields=["subscription_tier"])
    services.check_source_quota(tenant_a)  # nguồn thứ hai vẫn được


def test_enterprise_plan_has_no_source_limit(tenant_a):
    tenant_a.subscription_tier = "enterprise"
    tenant_a.save(update_fields=["subscription_tier"])
    for index in range(12):
        KnowledgeSource.objects.create(
            tenant=tenant_a, name=f"N{index}", kind=SourceKind.WEB, url=f"https://x{index}.test/"
        )
    services.check_source_quota(tenant_a)
    assert services.max_sources(tenant_a) is None


def test_sync_stops_at_plan_doc_limit(monkeypatch, tenant_a, source):
    tenant_a.subscription_tier = "basic"
    tenant_a.save(update_fields=["subscription_tier"])
    monkeypatch.setitem(services.PLAN_MAX_DOCS, "basic", 2)
    _reads(
        monkeypatch,
        [RawDoc(title=f"Bài {i}", url=f"https://khach.example/{i}", text="x") for i in range(5)],
    )
    result = services.sync_source(source)

    assert result["added"] == 2
    assert result["skipped"] == 3
    assert KnowledgeDoc.objects.filter(tenant=tenant_a).count() == 2


# --- cầu nối sang kho quà --------------------------------------------------------------


@pytest.fixture
def gifts_app():
    """Bỏ qua ca thử khi bản cài chưa có app quà (apps.gifts đang ở PR riêng)."""
    from django.apps import apps as django_apps

    if not django_apps.is_installed("apps.gifts"):
        pytest.skip("bản cài này chưa có apps.gifts")
    return django_apps.get_model("gifts", "GiftItem")


def test_publish_without_gifts_app_is_harmless(tenant_a):
    from django.apps import apps as django_apps

    if django_apps.is_installed("apps.gifts"):
        pytest.skip("bản cài này có apps.gifts")
    assert services.publish_to_gifts(tenant_a) == {
        "created": 0,
        "updated": 0,
        "available": False,
    }


def test_publish_only_approved_docs(gifts_app, tenant_a, source):
    KnowledgeDoc.objects.create(
        tenant=tenant_a, source=source, title="Đã duyệt", approved_as_gift=True
    )
    KnowledgeDoc.objects.create(tenant=tenant_a, source=source, title="Chưa duyệt")

    result = services.publish_to_gifts(tenant_a)

    assert result["created"] == 1
    titles = list(gifts_app.objects.filter(tenant=tenant_a).values_list("title", flat=True))
    assert titles == ["Đã duyệt"]


def test_published_gift_belongs_to_the_doc_owner_only(gifts_app, tenant_a, tenant_b, source):
    KnowledgeDoc.objects.create(
        tenant=tenant_a, source=source, title="Quà của A", approved_as_gift=True
    )
    services.publish_to_gifts(tenant_a)

    assert gifts_app.objects.filter(tenant=tenant_b).count() == 0
    assert gifts_app.objects.filter(tenant=tenant_a).count() == 1


def test_publish_twice_updates_instead_of_duplicating(gifts_app, tenant_a, source):
    doc = KnowledgeDoc.objects.create(
        tenant=tenant_a, source=source, title="Bản đầu", approved_as_gift=True
    )
    services.publish_to_gifts(tenant_a)
    doc.title = "Bản sửa"
    doc.save(update_fields=["title"])
    result = services.publish_to_gifts(tenant_a)

    assert result == {"created": 0, "updated": 1, "available": True}
    assert gifts_app.objects.get(tenant=tenant_a).title == "Bản sửa"


def test_publish_never_rewrites_a_gift_already_sent(gifts_app, tenant_a, source):
    """Khách đã nhận bản cũ rồi thì đổi nội dung sẽ lệch với thứ họ cầm trong tay."""
    doc = KnowledgeDoc.objects.create(
        tenant=tenant_a, source=source, title="Đã gửi", approved_as_gift=True
    )
    services.publish_to_gifts(tenant_a)
    item = gifts_app.objects.get(tenant=tenant_a)
    item.posted_count = 1
    item.save(update_fields=["posted_count"])

    doc.title = "Sửa sau khi đã gửi"
    doc.save(update_fields=["title"])
    services.publish_to_gifts(tenant_a)

    item.refresh_from_db()
    assert item.title == "Đã gửi"
