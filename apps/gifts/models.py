"""Kho quà: the gifts the assistant hands out in Zalo groups.

One row = one gift in a tenant's own library (CLAUDE.md rule 1: the store is per tenant, never
shared, so a tenant renting the software loads its own gifts from its own spreadsheet).

The owner keeps the master list in Google Sheets; ``manage.py import_gifts`` copies it in and
keeps ``code`` as the key, so re-running the import updates rows instead of duplicating them.
"""

from __future__ import annotations

from django.db import models

from common.models import TenantScopedModel


class GiftItem(TenantScopedModel):
    #: Mã quà in the owner's sheet, e.g. "#S-002". Unique inside a tenant.
    code = models.CharField(max_length=32)
    title = models.CharField(max_length=300)
    #: Bộ phận the gift is written for ("Kinh doanh", "Kế toán"...). Free text: the sheet's
    #: "Nhóm khách" column is prose, and a fixed list would drop what the owner wrote.
    department = models.CharField(max_length=120, blank=True)
    topic = models.CharField(max_length=300, blank=True)
    gift_type = models.CharField(max_length=60, blank=True)
    #: Link to the gift itself (column "Link file"). Empty = cannot be handed out yet.
    file_url = models.URLField(max_length=500, blank=True)
    #: Only approved gifts may be posted; the sheet marks them "ĐÃ DUYỆT" or "BỎ".
    approved = models.BooleanField(default=False)
    approval_note = models.CharField(max_length=200, blank=True)
    #: Turned off by hand without deleting history (a gift that went out of date).
    is_active = models.BooleanField(default=True)
    #: How many times the gift has been posted, so the rota does not repeat one too soon.
    posted_count = models.PositiveIntegerField(default=0)
    last_posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "code"], name="unique_gift_code_per_tenant")
        ]

    def __str__(self):
        return f"{self.code} {self.title}"[:80]

    @property
    def is_ready(self) -> bool:
        """Can this gift be posted at all: approved, on, and with a link to hand over."""
        return bool(self.approved and self.is_active and self.file_url)
