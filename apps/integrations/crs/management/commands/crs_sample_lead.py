"""Run one sample (demo) lead through the tenant's CRS connector, synchronously.

    python manage.py crs_sample_lead --tenant <id|slug>

Run it twice: the first run creates the lead, the second finds the same phone and only adds a
note. Sample leads are data_origin=demo and carry a fixed test phone number.
"""

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.accounts.models import Tenant
from apps.integrations.crs import services
from apps.integrations.crs.models import CRSLead, CRSSettings

SAMPLE_PHONE = "0900000001"
SAMPLE_TRANSCRIPT = (
    "[06/12 19:30] Khách mẫu: Chào anh, bên em là chuỗi spa 3 chi nhánh ở Đà Nẵng\n"
    "[06/12 19:31] Mình: Dạ chào chị, chị đang cần hỗ trợ gì ạ?\n"
    "[06/12 19:32] Khách mẫu: Bên em muốn dùng AI trả lời tin nhắn khách và nhắc lịch hẹn, "
    "khoảng 25 nhân viên. Số em 0900 000 001, anh tư vấn giúp em nhé"
)


class Command(BaseCommand):
    help = "Push one sample (demo) lead to the tenant's CRS connector and print the result."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True, help="Tenant id or slug")

    def handle(self, *args, **options):
        key = options["tenant"]
        tenant = Tenant.objects.filter(**({"pk": key} if key.isdigit() else {"slug": key}))
        tenant = tenant.first()
        if tenant is None:
            raise CommandError(f"Tenant {key} not found")
        if not services.enabled():
            raise CommandError("CRS_INTEGRATION_ENABLED=false in .env")
        config = CRSSettings.objects.for_tenant(tenant).first()
        if config is None or not config.enabled:
            raise CommandError("This tenant has no enabled CRS settings (admin › Cấu hình CRS)")
        lead = CRSLead.objects.create(
            tenant=tenant,
            phone=SAMPLE_PHONE,
            full_name="Khách mẫu (thử nghiệm Zalo AI)",
            company="Spa Mẫu Đà Nẵng",
            role="Chủ chuỗi",
            need_group="Trợ lý AI chăm sóc khách",
            field="Spa, làm đẹp",
            scale="3 chi nhánh, khoảng 25 nhân viên",
            problem="Dùng AI trả lời tin nhắn khách và nhắc lịch hẹn",
            summary="Chuỗi spa 3 chi nhánh ở Đà Nẵng muốn AI trả lời tin nhắn, nhắc lịch hẹn",
            source=services.source_label(config, config.notify_channel),
            transcript=SAMPLE_TRANSCRIPT,
            captured_at=timezone.now(),
            data_origin="demo",
        )
        services.notify_new_lead(lead.pk)  # both channels, like a real lead
        lead = services.push_lead(lead.pk)
        self.stdout.write(
            f"lead #{lead.pk}: status={lead.status} action={lead.action or '-'} "
            f"crs_id={lead.crs_lead_id or '-'} adapter={lead.adapter or '-'} "
            f"notify={lead.notify_status or '-'} error={lead.last_error or '-'}"
        )
        lead.refresh_from_db()
        self.stdout.write(services.summary_text(lead))
