"""Đọc lại kho tri thức của mọi khách mỗi ngày, rồi cập nhật kho quà của chính họ."""

from __future__ import annotations

import logging

from celery import shared_task

from apps.accounts.models import Tenant

from . import services
from .models import KnowledgeSource

logger = logging.getLogger(__name__)


@shared_task(ignore_result=True)
def refresh_knowledge_sources() -> int:
    """Đọc lại nguồn của mọi tenant còn hoạt động; trả về số tenant đã đọc."""
    tenant_ids = (
        KnowledgeSource.objects.filter(is_active=True)
        .values_list("tenant_id", flat=True)
        .distinct()
    )
    done = 0
    for tenant in Tenant.objects.filter(pk__in=list(tenant_ids), is_active=True):
        totals = services.sync_tenant(tenant)
        services.publish_to_gifts(tenant)
        logger.info("knowledge refreshed for tenant %s: %s", tenant.pk, totals)
        done += 1
    return done
