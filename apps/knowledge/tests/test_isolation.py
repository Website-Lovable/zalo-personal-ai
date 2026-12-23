"""Kho tri thức của khách nào chỉ khách đó thấy (CLAUDE.md quy tắc 1).

Đây là lỗi anh Sơn nêu 23/12/2026 - khách AIVA bị gửi quà của chủ ứng dụng - nên mỗi đường
vào kho đều phải có một ca thử chống rò rỉ chéo tenant.
"""

from __future__ import annotations

import pytest

from apps.knowledge.models import KnowledgeDoc, KnowledgeSource, SourceKind

pytestmark = pytest.mark.django_db


@pytest.fixture
def source_a(tenant_a):
    return KnowledgeSource.objects.create(
        tenant=tenant_a, name="Blog A", kind=SourceKind.WEB, url="https://a.example/blog"
    )


@pytest.fixture
def source_b(tenant_b):
    return KnowledgeSource.objects.create(
        tenant=tenant_b, name="Blog B", kind=SourceKind.WEB, url="https://b.example/blog"
    )


@pytest.fixture
def doc_b(tenant_b, source_b):
    return KnowledgeDoc.objects.create(
        tenant=tenant_b, source=source_b, title="Tài liệu riêng của B", approved_as_gift=True
    )


def test_source_list_shows_only_own_tenant(client_a, source_a, source_b):
    response = client_a.get("/api/knowledge/sources/")
    assert response.status_code == 200
    names = [row["name"] for row in response.json()["results"]]
    assert names == ["Blog A"]


def test_cannot_read_another_tenant_source(client_a, source_b):
    assert client_a.get(f"/api/knowledge/sources/{source_b.pk}/").status_code == 404


def test_cannot_edit_another_tenant_source(client_a, source_b):
    response = client_a.patch(
        f"/api/knowledge/sources/{source_b.pk}/", {"name": "Chiếm"}, format="json"
    )
    assert response.status_code == 404
    source_b.refresh_from_db()
    assert source_b.name == "Blog B"


def test_cannot_delete_another_tenant_source(client_a, source_b):
    assert client_a.delete(f"/api/knowledge/sources/{source_b.pk}/").status_code == 404
    assert KnowledgeSource.objects.filter(pk=source_b.pk).exists()


def test_cannot_sync_another_tenant_source(client_a, source_b):
    assert client_a.post(f"/api/knowledge/sources/{source_b.pk}/sync/").status_code == 404


def test_doc_list_shows_only_own_tenant(client_a, doc_b):
    response = client_a.get("/api/knowledge/docs/")
    assert response.status_code == 200
    assert response.json()["results"] == []


def test_cannot_approve_another_tenant_doc_as_gift(client_a, doc_b):
    response = client_a.patch(
        f"/api/knowledge/docs/{doc_b.pk}/", {"approved_as_gift": False}, format="json"
    )
    assert response.status_code == 404
    doc_b.refresh_from_db()
    assert doc_b.approved_as_gift is True


def test_cannot_attach_doc_to_another_tenant_source(client_a, source_b, tenant_a):
    """Đoán id nguồn của tenant khác cũng không gắn được tài liệu vào đó."""
    response = client_a.post(
        "/api/knowledge/docs/",
        {"source": source_b.pk, "title": "Chen vào kho của B"},
        format="json",
    )
    assert response.status_code == 400
    assert not KnowledgeDoc.objects.filter(source=source_b).exists()


def test_summary_counts_only_own_tenant(client_a, source_a, source_b, doc_b):
    body = client_a.get("/api/knowledge/summary/").json()
    assert body["sources"] == 1
    assert body["docs"] == 0
    assert body["approved_gifts"] == 0
