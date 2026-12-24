"""Đọc nguồn về kho, và đem tài liệu đã duyệt ra làm quà của CHÍNH tenant đó.

Mọi truy vấn ở đây nhận ``tenant`` làm tham số đầu và lọc theo nó (CLAUDE.md quy tắc 1): một
tenant không bao giờ đọc được, cũng không bao giờ gửi đi, tài liệu của tenant khác.
"""

from __future__ import annotations

import hashlib
import logging

from django.apps import apps as django_apps
from django.utils import timezone

from apps.ai_engine.knowledge import FetchError

from .models import KnowledgeDoc, KnowledgeSource, SourceKind
from .readers import read_source

logger = logging.getLogger(__name__)

#: Số nguồn tối đa mỗi gói (None = không giới hạn). Anh Sơn 23/12/2026.
PLAN_MAX_SOURCES = {"basic": 1, "pro": 5, "enterprise": None}
#: Số tài liệu tối đa trong kho mỗi gói, để một blog lớn không làm phình cơ sở dữ liệu.
PLAN_MAX_DOCS = {"basic": 50, "pro": 500, "enterprise": None}


class KnowledgeError(Exception):
    """Lý do (tiếng Việt) một thao tác với kho tri thức không chạy được."""


def _tier(tenant) -> str:
    tier = getattr(tenant, "subscription_tier", "basic")
    return tier if tier in PLAN_MAX_SOURCES else "basic"


def max_sources(tenant) -> int | None:
    return PLAN_MAX_SOURCES[_tier(tenant)]


def max_docs(tenant) -> int | None:
    return PLAN_MAX_DOCS[_tier(tenant)]


def check_source_quota(tenant) -> None:
    """Raise ``KnowledgeError`` khi tenant đã dùng hết số nguồn của gói."""
    limit = max_sources(tenant)
    if limit is None:
        return
    used = KnowledgeSource.objects.filter(tenant=tenant).count()
    if used >= limit:
        from common.limits import TIER_DISPLAY

        name = TIER_DISPLAY.get(_tier(tenant), _tier(tenant))
        raise KnowledgeError(
            f"Gói {name} chỉ cho phép {limit} nguồn tri thức. "
            "Hãy xóa bớt một nguồn, hoặc nâng cấp gói để thêm."
        )


def check_doc_quota(tenant, adding: int = 1) -> None:
    limit = max_docs(tenant)
    if limit is None:
        return
    used = KnowledgeDoc.objects.filter(tenant=tenant).count()
    if used + adding > limit:
        from common.limits import TIER_DISPLAY

        name = TIER_DISPLAY.get(_tier(tenant), _tier(tenant))
        raise KnowledgeError(f"Kho của gói {name} chứa tối đa {limit} tài liệu (đang có {used}).")


def _hash(doc) -> str:
    return hashlib.sha256(f"{doc.title}\n{doc.summary}\n{doc.text}".encode()).hexdigest()


def sync_source(source: KnowledgeSource) -> dict:
    """Đọc lại một nguồn. Trả về số tài liệu thêm mới / cập nhật / bỏ qua.

    Đọc hỏng thì GIỮ NGUYÊN tài liệu lần trước và ghi lý do vào ``last_error``: khách thà có
    kho cũ còn hơn mất kho vì link hỏng một hôm.
    """
    tenant = source.tenant
    if source.kind == SourceKind.UPLOAD:
        raise KnowledgeError("Nguồn tải file không đọc tự động được; hãy tải file lên.")
    if not source.url:
        raise KnowledgeError("Nguồn này chưa có link.")

    try:
        raw_docs = read_source(source.kind, source.url)
    except FetchError as exc:
        source.last_error = str(exc)[:255]
        source.last_synced_at = timezone.now()
        source.save(update_fields=["last_error", "last_synced_at", "updated_at"])
        raise KnowledgeError(str(exc)) from exc

    added = updated = skipped = 0
    limit = max_docs(tenant)
    total = KnowledgeDoc.objects.filter(tenant=tenant).count()
    for raw in raw_docs:
        existing = (
            KnowledgeDoc.objects.filter(source=source, external_key=raw.key).first()
            if raw.key
            else None
        )
        digest = _hash(raw)
        if existing is not None:
            if existing.content_hash == digest:
                skipped += 1
                continue
            existing.title = raw.title
            existing.url = raw.url
            existing.summary = raw.summary
            existing.text = raw.text
            existing.content_hash = digest
            existing.save(
                update_fields=["title", "url", "summary", "text", "content_hash", "updated_at"]
            )
            updated += 1
            continue
        if limit is not None and total >= limit:
            skipped += 1
            continue
        KnowledgeDoc.objects.create(
            tenant=tenant,
            data_origin=source.data_origin,
            source=source,
            title=raw.title,
            url=raw.url,
            summary=raw.summary,
            text=raw.text,
            department=source.department,
            external_key=raw.key,
            content_hash=digest,
        )
        total += 1
        added += 1

    source.last_error = ""
    source.last_synced_at = timezone.now()
    source.doc_count = KnowledgeDoc.objects.filter(source=source).count()
    source.save(update_fields=["last_error", "last_synced_at", "doc_count", "updated_at"])
    return {"added": added, "updated": updated, "skipped": skipped}


def sync_tenant(tenant) -> dict:
    """Đọc lại mọi nguồn đang bật của một tenant; một nguồn hỏng không chặn các nguồn khác."""
    totals = {"added": 0, "updated": 0, "skipped": 0, "errors": 0}
    sources = KnowledgeSource.objects.filter(tenant=tenant, is_active=True).exclude(
        kind=SourceKind.UPLOAD
    )
    for source in sources:
        try:
            result = sync_source(source)
        except KnowledgeError:
            totals["errors"] += 1
            continue
        for key in ("added", "updated", "skipped"):
            totals[key] += result[key]
    return totals


def gift_candidates(tenant):
    """Tài liệu của chính tenant này đủ điều kiện đem ra làm quà trong nhóm Zalo."""
    return KnowledgeDoc.objects.filter(
        tenant=tenant, is_active=True, approved_as_gift=True
    ).select_related("source")


def publish_to_gifts(tenant) -> dict:
    """Đẩy tài liệu đã duyệt của tenant vào kho quà CỦA CHÍNH TENANT ĐÓ.

    Đây là chỗ vá lỗi anh Sơn nêu 23/12/2026: trước đây kho quà chỉ nạp được bằng lệnh CLI của
    người vận hành, nên khách thuê phần mềm không có quà của mình. Nay khách khai báo nguồn,
    duyệt tài liệu, và quà sinh ra mang đúng ``tenant`` của họ.

    Chạy được chỉ khi ứng dụng có app quà (``apps.gifts``); không có thì trả về số 0 và không
    làm gì, để kho tri thức vẫn dùng được một mình.
    """
    if not django_apps.is_installed("apps.gifts"):
        return {"created": 0, "updated": 0, "available": False}

    GiftItem = django_apps.get_model("gifts", "GiftItem")
    created = updated = 0
    for doc in gift_candidates(tenant):
        code = f"KT-{doc.pk}"
        values = {
            "title": doc.title[:300],
            "department": doc.department or (doc.source.department if doc.source else ""),
            "topic": doc.summary[:300],
            "gift_type": "Tài liệu",
            "file_url": doc.url or "",
            "approved": True,
            "is_active": True,
            "approval_note": "Khách tự duyệt trong Kho tri thức",
            "data_origin": doc.data_origin,
        }
        item, is_new = GiftItem.objects.get_or_create(tenant=tenant, code=code, defaults=values)
        if is_new:
            if doc.file:
                item.file = doc.file.name
                item.save(update_fields=["file"])
            created += 1
            continue
        # Món đã gửi đi rồi thì không sửa nữa: khách đã nhận bản cũ, đổi nội dung sẽ lệch.
        if item.posted_count:
            continue
        for key, value in values.items():
            setattr(item, key, value)
        if doc.file:
            item.file = doc.file.name
        item.save()
        updated += 1
    return {"created": created, "updated": updated, "available": True}
