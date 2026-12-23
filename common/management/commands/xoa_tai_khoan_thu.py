"""Xóa sạch bộ tài khoản thử do ``tao_tai_khoan_thu`` dựng ra.

    python manage.py xoa_tai_khoan_thu

Chỉ đụng tới tenant của bộ thử: slug nằm đúng trong :data:`TRIAL_SLUGS`, hoặc tenant mang dấu
``settings["demo_account"]`` kèm slug ``thu-*`` (bộ cũ). Tenant thật tình cờ có slug bắt đầu bằng
``thu-`` (ví dụ ``thu-zalo-phu`` của chính chủ) KHÔNG bị chọn, nếu không lệnh sẽ luôn dừng vì
tenant đó không mang dấu và bộ thử không bao giờ dọn được.

Vẫn giữ hai lớp chặn: tenant được chọn phải mang dấu tài khoản thử, và nếu trong đó có bất kỳ bản
ghi nào ``data_origin=real`` thì dừng và báo, không xóa (CLAUDE.md quy tắc 6).
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from apps.accounts.models import Tenant, User
from apps.channels.models import Channel, ChannelRiskAcknowledgement
from apps.contacts.models import Contact
from apps.conversations.models import Conversation, Message
from apps.groups.models import ZaloGroup
from common.demo_accounts import SLUG_PREFIX, TRIAL_SLUGS, is_trial_tenant
from common.models import DataOrigin

#: Model nghiệp vụ kiểm trước khi xóa: có bản ghi thật thì chắc chắn không phải tenant thử.
GUARDED = (Channel, Contact, Conversation, Message, ZaloGroup)


class Command(BaseCommand):
    help = "Xóa bộ tài khoản thử (tenant thu-*) cùng toàn bộ dữ liệu giả lập của chúng."

    @transaction.atomic
    def handle(self, *args, **options):
        tenants = list(
            Tenant.objects.filter(
                Q(slug__in=TRIAL_SLUGS)
                | Q(settings__demo_account=True, slug__startswith=SLUG_PREFIX)
            )
        )
        if not tenants:
            self.stdout.write("Không có tenant thử nào để xóa.")
            return

        for tenant in tenants:
            if not is_trial_tenant(tenant):
                raise CommandError(
                    f"Tenant '{tenant.slug}' không mang dấu tài khoản thử. Dừng lại, không xóa gì."
                )
            for model in GUARDED:
                real = model.objects.for_tenant(tenant).filter(data_origin=DataOrigin.REAL).count()
                if real:
                    raise CommandError(
                        f"Tenant '{tenant.slug}' có {real} bản ghi thật ({model.__name__}). "
                        "Dừng lại, không xóa gì."
                    )

        for tenant in tenants:
            name, slug, tenant_id = tenant.name, tenant.slug, tenant.pk
            # ``ChannelRiskAcknowledgement.acknowledged_by`` là PROTECT, nên phải xóa xác nhận
            # rủi ro trước rồi mới xóa tenant (giống luồng xóa tenant ở Operator Console).
            ChannelRiskAcknowledgement.objects.filter(tenant=tenant).delete()
            tenant.delete()  # xóa xong thì tenant.pk = None, nên lọc user theo id đã giữ lại
            User.objects.filter(tenant_id=tenant_id).delete()
            extra = "" if slug in TRIAL_SLUGS else " (ngoài bộ mặc định)"
            self.stdout.write(self.style.SUCCESS(f"Đã xóa tenant thử '{name}' [{slug}]{extra}."))
