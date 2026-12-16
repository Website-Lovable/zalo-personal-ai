"""Nạp kho quà từ CSV: đúng tenant, không trùng, quà chưa duyệt không dùng được."""

import pytest
from django.core.management import CommandError, call_command

from apps.gifts.models import GiftItem
from tests.factories import TenantFactory

pytestmark = pytest.mark.django_db

HEADER = "Mã quà,Tên quà,Loại quà,Chủ đề,Nhóm khách,Trạng thái duyệt,Link file\n"
ROWS = (
    "#S-002,Khách nói đắt quá,DÙNG THỬ,Trả lời khách chê đắt,Sales,"
    "ĐÃ DUYỆT 05/12 14:40,https://docs.google.com/document/d/abc/edit\n"
    "#B-010,Công ty đang ở bậc mấy,DÙNG THỬ,Mức độ dùng AI,Chủ DN,"
    "BỎ (anh Sơn chọn gói mới),https://docs.google.com/document/d/def/edit\n"
)


def _csv(tmp_path, body=HEADER + ROWS):
    path = tmp_path / "kho-qua.csv"
    path.write_text(body, encoding="utf-8")
    return str(path)


def test_imports_rows_and_marks_only_approved_gifts_ready(tmp_path):
    tenant = TenantFactory()

    call_command("import_gifts", tenant=str(tenant.pk), file=_csv(tmp_path))

    gifts = {gift.code: gift for gift in GiftItem.objects.all()}
    assert set(gifts) == {"#S-002", "#B-010"}
    assert gifts["#S-002"].department == "Sales"
    assert gifts["#S-002"].is_ready is True
    assert gifts["#B-010"].approved is False
    assert gifts["#B-010"].is_ready is False  # quà đã BỎ không bao giờ được đăng


def test_rerun_updates_instead_of_duplicating(tmp_path):
    tenant = TenantFactory()
    call_command("import_gifts", tenant=str(tenant.pk), file=_csv(tmp_path))

    changed = HEADER + ROWS.replace("Khách nói đắt quá", "Khách chê đắt - bản 2")
    call_command("import_gifts", tenant=str(tenant.pk), file=_csv(tmp_path, changed))

    assert GiftItem.objects.filter(code="#S-002").count() == 1
    assert GiftItem.objects.get(code="#S-002").title == "Khách chê đắt - bản 2"


def test_gift_store_is_per_tenant(tmp_path):
    """CLAUDE.md rule 1 + quyết định 16/12: kho quà của tenant nào tenant đó dùng."""
    one, two = TenantFactory(), TenantFactory()
    call_command("import_gifts", tenant=str(one.pk), file=_csv(tmp_path))

    assert GiftItem.objects.for_tenant(one).count() == 2
    assert GiftItem.objects.for_tenant(two).count() == 0


def test_dry_run_writes_nothing(tmp_path):
    tenant = TenantFactory()
    call_command("import_gifts", tenant=str(tenant.pk), file=_csv(tmp_path), dry_run=True)
    assert GiftItem.objects.count() == 0


def test_missing_column_is_refused(tmp_path):
    tenant = TenantFactory()
    body = "Mã quà,Tên quà\n#S-002,Khách nói đắt quá\n"
    with pytest.raises(CommandError, match="thiếu cột"):
        call_command("import_gifts", tenant=str(tenant.pk), file=_csv(tmp_path, body))
