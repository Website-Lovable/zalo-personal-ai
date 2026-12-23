"""Bộ tài khoản thử: tạo được, chỉ sinh dữ liệu demo, không đụng tenant thật, xóa sạch được."""

from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.accounts.models import Tenant, User
from apps.channels.models import Channel
from apps.contacts.models import Contact
from apps.conversations.models import Conversation, Message
from apps.groups.models import GroupReplyDraft, ZaloGroup
from apps.knowledge.models import KnowledgeDoc
from apps.permissions.models import ApprovalQueue
from common.demo_accounts import ROLE_LOGIN, TRIAL_SLUGS, login_for
from common.models import DataOrigin

pytestmark = pytest.mark.django_db


def _run(*args):
    out = StringIO()
    call_command("tao_tai_khoan_thu", *args, stdout=out)
    return out.getvalue()


def test_tao_tai_khoan_thu_dung_3_goi_va_5_vai():
    output = _run("--mat-khau", "Thu-2026-abc")

    tiers = dict(
        Tenant.objects.filter(slug__in=TRIAL_SLUGS).values_list("slug", "subscription_tier")
    )
    assert tiers == {"thu-base": "basic", "thu-pro": "pro", "thu-enterprise": "enterprise"}

    for slug in TRIAL_SLUGS:
        tenant = Tenant.objects.get(slug=slug)
        assert tenant.settings["demo_account"] is True
        # Nếu không bật, mọi số liệu và danh sách sẽ trống vì bản ghi demo bị ẩn.
        assert tenant.settings["ui"]["show_demo"] is True
        roles = set(User.objects.filter(tenant=tenant).values_list("role", flat=True))
        assert roles == set(ROLE_LOGIN)
        user = User.objects.get(username=login_for(slug, "owner"))
        assert user.check_password("Thu-2026-abc")
        assert not user.is_staff and not user.is_superuser
        # Màn hình không trống: có kênh, liên hệ, hội thoại, nhóm, quà.
        assert Channel.objects.for_tenant(tenant).exists()
        assert Contact.objects.for_tenant(tenant).exists()
        assert Conversation.objects.for_tenant(tenant).exists()
        assert ZaloGroup.objects.for_tenant(tenant).exists()
        assert KnowledgeDoc.objects.for_tenant(tenant).filter(approved_as_gift=True).exists()
        for model in (Channel, Contact, Conversation, Message, ZaloGroup, KnowledgeDoc):
            origins = set(model.objects.for_tenant(tenant).values_list("data_origin", flat=True))
            assert origins == {DataOrigin.DEMO}, (model.__name__, origins)

    pro = Tenant.objects.get(slug="thu-pro")
    assert ApprovalQueue.objects.for_tenant(pro).filter(status="pending").exists()
    assert GroupReplyDraft.objects.for_tenant(pro).filter(status="pending").exists()
    assert Channel.objects.for_tenant(pro).count() == 2
    assert "Thu-2026-abc" in output and "thu-pro.test" in output


def test_chay_lai_khong_nhan_doi_du_lieu():
    _run()
    base = Tenant.objects.get(slug="thu-base")
    before = Contact.objects.for_tenant(base).count()
    _run()
    assert Contact.objects.for_tenant(base).count() == before
    assert User.objects.filter(tenant=base).count() == len(ROLE_LOGIN)


def test_xuat_bang_ra_file(tmp_path):
    path = tmp_path / "bang.md"
    _run("--xuat", str(path))
    text = path.read_text(encoding="utf-8")
    assert "TÀI KHOẢN THỬ" in text and "chu@thu-base.test" in text
    assert "#/plan" in text  # chỉ chỗ xem luồng mua / nâng gói


def test_khong_dung_vao_tenant_that_trung_slug():
    Tenant.objects.create(name="Khách thật", slug="thu-pro", subscription_tier="pro")
    with pytest.raises(CommandError, match="KHÔNG mang dấu"):
        _run()


def test_xoa_tai_khoan_thu_xoa_sach():
    _run()
    call_command("xoa_tai_khoan_thu", stdout=StringIO())
    assert not Tenant.objects.filter(slug__in=TRIAL_SLUGS).exists()
    assert not User.objects.filter(username__endswith=".test").exists()
    assert not Contact.objects.filter(display_name__contains="(thử)").exists()


def test_xoa_tu_choi_khi_co_du_lieu_that():
    _run()
    base = Tenant.objects.get(slug="thu-base")
    Contact.objects.filter(tenant=base).update(data_origin=DataOrigin.REAL)
    with pytest.raises(CommandError, match="bản ghi thật"):
        call_command("xoa_tai_khoan_thu", stdout=StringIO())
    assert Tenant.objects.filter(slug="thu-base").exists()


def test_reset_dung_lai_tu_dau():
    _run()
    base = Tenant.objects.get(slug="thu-base")
    Contact.objects.for_tenant(base).first().delete()
    _run("--reset")
    assert Tenant.objects.filter(slug__in=TRIAL_SLUGS).count() == 3
    assert Contact.objects.for_tenant(Tenant.objects.get(slug="thu-base")).count() == 3


def test_xoa_bo_qua_tenant_that_trung_tien_to_thu():
    """Tenant thật `thu-zalo-phu` của chính chủ không được làm kẹt lệnh dọn bộ thử."""
    _run()
    that = Tenant.objects.create(
        name="Trợ lý Zalo AI Son Nguyen", slug="thu-zalo-phu", subscription_tier="enterprise"
    )
    call_command("xoa_tai_khoan_thu", stdout=StringIO())
    assert not Tenant.objects.filter(slug__in=TRIAL_SLUGS).exists()
    assert Tenant.objects.filter(pk=that.pk).exists()
