"""Đường API khách dùng: khai báo nguồn, tải file lên, đồng bộ, duyệt làm quà."""

from __future__ import annotations

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.knowledge import services
from apps.knowledge.models import KnowledgeDoc, KnowledgeSource, SourceKind
from apps.knowledge.readers import RawDoc

pytestmark = pytest.mark.django_db


@pytest.fixture
def upload_source(tenant_a):
    return KnowledgeSource.objects.create(
        tenant=tenant_a, name="File máy tôi", kind=SourceKind.UPLOAD
    )


def test_create_source_guesses_kind_from_link(client_a, tenant_a):
    response = client_a.post(
        "/api/knowledge/sources/",
        {"name": "Notion của tôi", "url": "https://quiinky.notion.site/bai-viet"},
        format="json",
    )
    assert response.status_code == 201, response.json()
    assert response.json()["kind"] == SourceKind.NOTION
    assert KnowledgeSource.objects.get(tenant=tenant_a).url.startswith("https://")


def test_create_source_refuses_link_source_without_url(client_a):
    response = client_a.post(
        "/api/knowledge/sources/", {"name": "Thiếu link", "kind": "web"}, format="json"
    )
    assert response.status_code == 400
    assert "url" in response.json()


def test_create_source_refuses_non_http_link(client_a):
    response = client_a.post(
        "/api/knowledge/sources/",
        {"name": "Sai", "kind": "web", "url": "file:///etc/passwd"},
        format="json",
    )
    assert response.status_code == 400


def test_upload_source_needs_no_url(client_a, tenant_a):
    response = client_a.post(
        "/api/knowledge/sources/", {"name": "File của tôi", "kind": "upload"}, format="json"
    )
    assert response.status_code == 201, response.json()
    assert response.json()["url"] == ""


def test_base_plan_blocks_a_second_source(client_a, tenant_a):
    tenant_a.subscription_tier = "basic"
    tenant_a.save(update_fields=["subscription_tier"])
    KnowledgeSource.objects.create(
        tenant=tenant_a, name="Đã có", kind=SourceKind.WEB, url="https://a.test/"
    )
    response = client_a.post(
        "/api/knowledge/sources/",
        {"name": "Nguồn thứ hai", "kind": "web", "url": "https://b.test/"},
        format="json",
    )
    assert response.status_code == 400
    assert "Base" in str(response.json())


def test_upload_stores_file_for_that_tenant(client_a, tenant_a, upload_source):
    response = client_a.post(
        f"/api/knowledge/sources/{upload_source.pk}/upload/",
        {
            "file": SimpleUploadedFile("qua.html", b"<html>Qua cua khach</html>"),
            "title": "Quà tháng 12",
            "department": "Marketing",
        },
        format="multipart",
    )
    assert response.status_code == 201, response.json()
    doc = KnowledgeDoc.objects.get(tenant=tenant_a)
    assert doc.title == "Quà tháng 12"
    assert doc.department == "Marketing"
    assert doc.file.name.endswith(".html")
    upload_source.refresh_from_db()
    assert upload_source.doc_count == 1


def test_upload_refuses_unknown_file_type(client_a, upload_source):
    response = client_a.post(
        f"/api/knowledge/sources/{upload_source.pk}/upload/",
        {"file": SimpleUploadedFile("virus.exe", b"MZ")},
        format="multipart",
    )
    assert response.status_code == 400
    assert KnowledgeDoc.objects.count() == 0


def test_upload_refuses_file_over_eight_megabytes(client_a, upload_source):
    big = SimpleUploadedFile("to.html", b"x" * (9 * 1024 * 1024))
    response = client_a.post(
        f"/api/knowledge/sources/{upload_source.pk}/upload/", {"file": big}, format="multipart"
    )
    assert response.status_code == 400
    assert "8 MB" in str(response.json())


def test_upload_needs_a_file(client_a, upload_source):
    response = client_a.post(
        f"/api/knowledge/sources/{upload_source.pk}/upload/", {}, format="multipart"
    )
    assert response.status_code == 400


def test_sync_endpoint_reads_the_source(client_a, tenant_a, monkeypatch):
    source = KnowledgeSource.objects.create(
        tenant=tenant_a, name="Blog", kind=SourceKind.RSS, url="https://khach.example/feed"
    )
    monkeypatch.setattr(
        services,
        "read_source",
        lambda kind, url: [RawDoc(title="Bài mới", url="https://khach.example/1", text="x")],
    )
    response = client_a.post(f"/api/knowledge/sources/{source.pk}/sync/")

    assert response.status_code == 200
    assert response.json()["added"] == 1
    assert KnowledgeDoc.objects.filter(tenant=tenant_a).count() == 1


def test_sync_endpoint_reports_a_broken_link_in_vietnamese(client_a, tenant_a, monkeypatch):
    from apps.ai_engine.knowledge import FetchError

    source = KnowledgeSource.objects.create(
        tenant=tenant_a, name="Blog", kind=SourceKind.WEB, url="https://khach.example/"
    )

    def broken(kind, url):
        raise FetchError("không tìm thấy tên miền")

    monkeypatch.setattr(services, "read_source", broken)
    response = client_a.post(f"/api/knowledge/sources/{source.pk}/sync/")

    assert response.status_code == 400
    assert "không tìm thấy tên miền" in response.json()["detail"]


def test_summary_reports_plan_limits(client_a, tenant_a):
    tenant_a.subscription_tier = "pro"
    tenant_a.save(update_fields=["subscription_tier"])
    body = client_a.get("/api/knowledge/summary/").json()
    assert body["max_sources"] == 5
    assert any(kind["value"] == "notion" for kind in body["kinds"])


def test_viewer_cannot_create_a_source(viewer_a, tenant_a):
    from conftest import auth_client

    response = auth_client(viewer_a).post(
        "/api/knowledge/sources/",
        {"name": "Thử", "kind": "web", "url": "https://a.test/"},
        format="json",
    )
    assert response.status_code == 403
    assert KnowledgeSource.objects.count() == 0
