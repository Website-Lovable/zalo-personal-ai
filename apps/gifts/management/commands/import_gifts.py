"""Nạp kho quà từ file CSV xuất ra từ Google Sheets của chính tenant.

The sheet is the owner's working document, so the import reads its Vietnamese headers as they
are and never writes back. Re-running it updates rows by ``Mã quà`` instead of duplicating
them, and a row whose approval cell does not say "ĐÃ DUYỆT" is stored with ``approved=False``
so it can never be posted by mistake.

    python manage.py import_gifts --tenant 2 --file kho-qua.csv
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import Tenant
from apps.gifts.models import GiftItem

COLUMNS = {
    "code": "Mã quà",
    "title": "Tên quà",
    "gift_type": "Loại quà",
    "topic": "Chủ đề",
    "department": "Nhóm khách",
    "approval": "Trạng thái duyệt",
    "file_url": "Link file",
}
#: Cột không bắt buộc: nguồn quà trên Drive (thư mục "Kết quả" theo ngày, file .html).
OPTIONAL_COLUMNS = {
    "source_file_id": "Mã file Drive",
    "source_folder": "Thư mục ngày",
    "produced_on": "Ngày sản xuất",
}
APPROVED_MARK = "ĐÃ DUYỆT"


def _date(value: str | None):
    """Đọc ngày kiểu 17.12.2026 / 17/12/2026 / 2026-12-17; không đọc được thì bỏ qua."""
    text = (value or "").strip()
    if not text:
        return None
    for fmt in ("%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _clean(value: str | None, limit: int) -> str:
    return (value or "").strip()[:limit]


def parse_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = [name for name in COLUMNS.values() if name not in (reader.fieldnames or [])]
        if missing:
            raise CommandError(f"File thiếu cột: {', '.join(missing)}")
        rows = []
        for raw in reader:
            code = _clean(raw.get(COLUMNS["code"]), 32)
            if not code:
                continue
            approval = (raw.get(COLUMNS["approval"]) or "").strip()
            rows.append(
                {
                    "code": code,
                    "title": _clean(raw.get(COLUMNS["title"]), 300),
                    "gift_type": _clean(raw.get(COLUMNS["gift_type"]), 60),
                    "topic": _clean(raw.get(COLUMNS["topic"]), 300),
                    "department": _clean(raw.get(COLUMNS["department"]), 120),
                    "file_url": _clean(raw.get(COLUMNS["file_url"]), 500),
                    "approved": approval.upper().startswith(APPROVED_MARK),
                    "approval_note": approval[:200],
                    "source_file_id": _clean(raw.get(OPTIONAL_COLUMNS["source_file_id"]), 120),
                    "source_folder": _clean(raw.get(OPTIONAL_COLUMNS["source_folder"]), 160),
                    "produced_on": _date(raw.get(OPTIONAL_COLUMNS["produced_on"])),
                }
            )
        return rows


class Command(BaseCommand):
    help = "Nạp kho quà của một tenant từ file CSV xuất từ Google Sheets."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True, help="ID hoặc slug của tenant")
        parser.add_argument("--file", required=True, help="Đường dẫn file CSV")
        parser.add_argument(
            "--dry-run", action="store_true", help="Chỉ đọc và báo cáo, không ghi vào CSDL"
        )

    def handle(self, *args, **options):
        tenant = self._tenant(options["tenant"])
        path = Path(options["file"])
        if not path.exists():
            raise CommandError(f"Không thấy file {path}")
        rows = parse_rows(path)
        if not rows:
            raise CommandError("File không có dòng quà nào")

        created = updated = 0
        for row in rows:
            if options["dry_run"]:
                continue
            _, was_created = GiftItem.objects.update_or_create(
                tenant=tenant, code=row.pop("code"), defaults=row
            )
            created += int(was_created)
            updated += int(not was_created)

        ready = sum(1 for row in rows if row["approved"] and row["file_url"])
        self.stdout.write(
            f"Đọc {len(rows)} quà, {ready} quà dùng được ngay "
            f"(mới {created}, cập nhật {updated}{', chạy thử' if options['dry_run'] else ''})."
        )

    def _tenant(self, value: str) -> Tenant:
        tenant = Tenant.objects.filter(pk=value).first() if value.isdigit() else None
        tenant = tenant or Tenant.objects.filter(slug=value).first()
        if tenant is None:
            raise CommandError(f"Không thấy tenant {value}")
        return tenant
