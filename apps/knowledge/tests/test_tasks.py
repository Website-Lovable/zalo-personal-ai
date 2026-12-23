"""Nhịp chạy hằng ngày: đọc lại kho của mọi khách còn hoạt động."""

from __future__ import annotations

import pytest

from apps.knowledge import services, tasks
from apps.knowledge.models import KnowledgeDoc, KnowledgeSource, SourceKind
from apps.knowledge.readers import RawDoc

pytestmark = pytest.mark.django_db


def test_daily_refresh_reads_every_tenant(monkeypatch, tenant_a, tenant_b):
    for tenant in (tenant_a, tenant_b):
        KnowledgeSource.objects.create(
            tenant=tenant, name="Blog", kind=SourceKind.WEB, url=f"https://{tenant.pk}.test/"
        )
    monkeypatch.setattr(
        services,
        "read_source",
        lambda kind, url: [RawDoc(title="Bài", url=url, text="Nội dung")],
    )

    assert tasks.refresh_knowledge_sources() == 2
    # Tài liệu của mỗi khách nằm đúng trong kho của khách đó.
    assert KnowledgeDoc.objects.filter(tenant=tenant_a).count() == 1
    assert KnowledgeDoc.objects.filter(tenant=tenant_b).count() == 1


def test_daily_refresh_skips_inactive_tenants(monkeypatch, tenant_a):
    KnowledgeSource.objects.create(
        tenant=tenant_a, name="Blog", kind=SourceKind.WEB, url="https://a.test/"
    )
    tenant_a.is_active = False
    tenant_a.save(update_fields=["is_active"])
    monkeypatch.setattr(services, "read_source", lambda kind, url: pytest.fail("không được gọi"))

    assert tasks.refresh_knowledge_sources() == 0


def test_daily_refresh_ignores_switched_off_sources(monkeypatch, tenant_a):
    KnowledgeSource.objects.create(
        tenant=tenant_a,
        name="Blog đã tắt",
        kind=SourceKind.WEB,
        url="https://a.test/",
        is_active=False,
    )
    monkeypatch.setattr(services, "read_source", lambda kind, url: pytest.fail("không được gọi"))

    assert tasks.refresh_knowledge_sources() == 0
