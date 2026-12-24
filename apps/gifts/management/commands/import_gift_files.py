"""Nạp chính file quà (.html) từ một thư mục trên máy vào kho quà.

Dùng khi máy không ra được Drive, hoặc khi Claude chuẩn bị quà hằng tuần và chép file vào máy:
``python manage.py import_gift_files "C:\\qua\\Thu 5_Ngay 17.12" --tenant son_owner``

Ghép file với dòng quà theo MÃ QUÀ nằm trong tên file ("#B-015", "B-015", "B015"); file nào
không đoán ra mã thì bỏ qua và báo tên, không đoán bừa.
"""

from __future__ import annotations

import re
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import Tenant
from apps.gifts.files import MAX_BYTES, file_name_for
from apps.gifts.models import GiftItem

CODE_RE = re.compile(r"#?\b([A-Za-z])[-_ ]?(\d{2,4})\b")


class Command(BaseCommand):
    help = "Nạp file .html của quà từ một thư mục vào kho quà của một tenant."

    def add_arguments(self, parser):
        parser.add_argument("folder", help="Thư mục chứa các file .html")
        parser.add_argument("--tenant", required=True, help="slug của tenant")
        parser.add_argument(
            "--replace",
            action="store_true",
            help="Ghi đè cả những món đã có sẵn file trong ứng dụng",
        )

    def handle(self, *args, **options):
        folder = Path(options["folder"])
        if not folder.is_dir():
            raise CommandError(f"Không thấy thư mục: {folder}")
        tenant = Tenant.objects.filter(slug=options["tenant"]).first()
        if tenant is None:
            raise CommandError(f"Không thấy tenant: {options['tenant']}")
        loaded = skipped = 0
        for path in sorted(folder.glob("*.html")):
            code = self._code_of(path.name)
            if not code:
                self.stdout.write(f"BỎ QUA (không rõ mã quà): {path.name}")
                skipped += 1
                continue
            gift = GiftItem.objects.filter(tenant=tenant, code__iendswith=code).first()
            if gift is None:
                self.stdout.write(f"BỎ QUA (kho không có mã {code}): {path.name}")
                skipped += 1
                continue
            if gift.file and not options["replace"]:
                skipped += 1
                continue
            data = path.read_bytes()
            if len(data) > MAX_BYTES:
                self.stdout.write(f"BỎ QUA (file quá nặng): {path.name}")
                skipped += 1
                continue
            gift.file.save(file_name_for(gift), ContentFile(data), save=True)
            loaded += 1
            self.stdout.write(f"Đã nạp {gift.code}: {path.name} ({len(data) // 1024} KB)")
        self.stdout.write(self.style.SUCCESS(f"Xong: nạp {loaded}, bỏ qua {skipped}."))

    @staticmethod
    def _code_of(name: str) -> str:
        match = CODE_RE.search(name)
        return f"{match.group(1).upper()}-{match.group(2)}" if match else ""
