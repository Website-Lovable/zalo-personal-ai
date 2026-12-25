"""Dựng bộ tài khoản thử (dữ liệu giả lập) để xem đúng giao diện khách của từng gói.

    python manage.py tao_tai_khoan_thu                 # tạo / bổ sung, in bảng tài khoản
    python manage.py tao_tai_khoan_thu --reset         # xóa bộ cũ rồi dựng lại từ đầu
    python manage.py tao_tai_khoan_thu --mat-khau abc  # dùng chung một mật khẩu
    python manage.py tao_tai_khoan_thu --xuat bang.md  # ghi thêm bảng ra file Markdown

Ba tenant (Base / Pro / Enterprise), mỗi tenant 5 vai (chủ, quản trị, trưởng nhóm, nhân viên,
chỉ xem) và vài kênh / nhóm / liên hệ / hội thoại / quà giả để màn hình không trống. Mọi bản ghi
là ``data_origin=demo`` và tenant có dấu ``settings["demo_account"]``; xóa sạch bằng
``manage.py xoa_tai_khoan_thu``. Lệnh không đụng tới tenant thật: gặp một slug ``thu-*`` không
mang dấu demo thì dừng.
"""

from __future__ import annotations

import secrets
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import ChannelMember, Tenant, User
from apps.ai_engine.models import CommunicationStyle, OwnerProfile
from apps.billing.models import PaymentOrder
from apps.channels.models import (
    RISK_STATEMENT_TEXT,
    RISK_STATEMENT_VERSION,
    Channel,
    ChannelMode,
    ChannelRiskAcknowledgement,
    ChannelType,
)
from apps.contacts.models import ConsentSource, ConsentStatus, Contact, ContactGroup
from apps.conversations.models import Conversation, Message, PendingOwnerSend
from apps.groups.models import GroupMessage, GroupReplyDraft, GroupStatus, ZaloGroup
from apps.integrations.crs.models import CRSLead
from apps.knowledge.models import KnowledgeDoc, KnowledgeSource, SourceKind
from apps.permissions.models import ApprovalQueue, PermissionRule
from common.demo_accounts import (
    MARKER,
    ROLE_LOGIN,
    ROLE_SEES,
    TRIAL_TENANTS,
    is_trial_tenant,
    login_for,
)
from common.limits import TIER_DISPLAY
from common.models import DataOrigin

DEMO = DataOrigin.DEMO

#: Mật khẩu thử: dễ đọc lại từ bảng, chỉ dùng cho tenant giả lập, không trùng mật khẩu thật.
ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"

ROLE_NAMES = {
    "owner": "Chủ tài khoản",
    "admin": "Quản trị",
    "team_lead": "Trưởng nhóm",
    "staff": "Nhân viên",
    "viewer": "Người chỉ xem",
}

CONTACT_NAMES = [
    ("Chị Lan", "customer", "need_approval"),
    ("Anh Minh", "customer", "auto_reply"),
    ("Cô Hoa", "family", "auto_reply"),
    ("Anh Tuấn", "customer", "need_approval"),
    ("Chị Thu", "customer", "auto_reply"),
    ("Bạn Nam", "friend", "auto_reply"),
    ("Chị Hương", "customer", "need_approval"),
    ("Anh Dũng", "customer", "auto_reply"),
    ("Cô Quyên", "family", "auto_reply"),
]

GROUP_NAMES = [
    "Lớp AI cho người đi làm",
    "Khách hàng thân thiết",
    "Nhóm chăm sóc học viên K12",
    "Cộng đồng bán hàng Zalo",
    "Nhóm nội bộ phòng kinh doanh",
]

GIFT_TITLES = [
    "Bộ câu lệnh AI cho phòng kinh doanh",
    "Checklist chăm sóc khách sau bán",
    "Mẫu kịch bản tư vấn qua Zalo",
    "Hướng dẫn dùng AI viết bài bán hàng",
    "Bộ 20 mẫu tin nhắn chốt đơn",
    "Cẩm nang xử lý từ chối của khách",
    "Mẫu báo cáo tuần cho đội sale",
    "Khung nội dung 30 ngày cho fanpage",
]


def make_password() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(10))


class Command(BaseCommand):
    help = "Tạo bộ tài khoản thử (dữ liệu giả lập) cho 3 gói Base / Pro / Enterprise."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Xóa bộ thử cũ rồi dựng lại.")
        parser.add_argument(
            "--mat-khau",
            dest="password",
            default=None,
            help="Dùng chung một mật khẩu cho mọi tài khoản thử (mặc định: mỗi tài khoản một mã).",
        )
        parser.add_argument(
            "--xuat",
            dest="export",
            default=None,
            help="Ghi bảng tài khoản ra file Markdown tại đường dẫn này.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if options["reset"]:
            from django.core.management import call_command

            call_command("xoa_tai_khoan_thu", stdout=self.stdout)

        rows = []
        for spec in TRIAL_TENANTS:
            tenant = self._tenant(spec)
            users = self._users(tenant, spec, options["password"])
            if not Channel.objects.for_tenant(tenant).exists():
                self._seed(tenant, spec, users["owner"][0])
            self._channel_access(tenant, users)
            for role in ROLE_LOGIN:
                user, password = users[role]
                rows.append(
                    {
                        "role": ROLE_NAMES[role],
                        "login": user.username,
                        "password": password,
                        "tier": TIER_DISPLAY[spec["tier"]],
                        "tenant": tenant.name,
                        "sees": ROLE_SEES[role],
                    }
                )

        table = self._table(rows)
        self.stdout.write(table)
        if options["export"]:
            with open(options["export"], "w", encoding="utf-8") as fh:
                fh.write(table + "\n")
            self.stdout.write(self.style.SUCCESS(f"Đã ghi bảng ra {options['export']}"))

    # --- tenant / users -------------------------------------------------

    def _tenant(self, spec) -> Tenant:
        tenant = Tenant.objects.filter(slug=spec["slug"]).first()
        if tenant and not is_trial_tenant(tenant):
            raise CommandError(
                f"Tenant '{spec['slug']}' đã tồn tại nhưng KHÔNG mang dấu tài khoản thử. "
                "Dừng lại để không đụng vào dữ liệu thật."
            )
        if tenant is None:
            tenant = Tenant(name=spec["name"], slug=spec["slug"])
        tenant.name = spec["name"]
        tenant.subscription_tier = spec["tier"]
        tenant.is_active = True
        # Dấu tài khoản thử + bật hiện dữ liệu demo, nếu không mọi số liệu sẽ bằng 0
        # (apps/dashboard/prefs.py ẩn bản ghi demo theo mặc định).
        settings = dict(tenant.settings or {})
        settings[MARKER] = True
        settings["ui"] = {**(settings.get("ui") or {}), "show_demo": True}
        tenant.settings = settings
        tenant.save()
        return tenant

    def _users(self, tenant, spec, shared_password) -> dict:
        out = {}
        for role in ROLE_LOGIN:
            username = login_for(spec["slug"], role)
            password = shared_password or make_password()
            user = User.objects.filter(username=username).first()
            if user and user.tenant_id != tenant.id:
                raise CommandError(f"Tài khoản '{username}' đang thuộc tenant khác. Dừng lại.")
            if user is None:
                user = User(username=username)
            user.tenant = tenant
            user.role = role
            user.email = username
            user.is_staff = False
            user.is_superuser = False
            user.staff_ref = f"thu-{role}-{tenant.id}"
            user.set_password(password)
            user.save()
            out[role] = (user, password)
        return out

    def _channel_access(self, tenant, users) -> None:
        """Roles below admin only see the channels they were given (accounts/visibility.py);
        without this the team lead, staff and viewer screens of the demo are empty."""
        for role in ("team_lead", "staff", "viewer"):
            for channel in Channel.objects.for_tenant(tenant):
                ChannelMember.objects.get_or_create(channel=channel, user=users[role][0])

    # --- demo data ------------------------------------------------------

    def _seed(self, tenant, spec, owner):
        now = timezone.now()
        common = {"tenant": tenant, "data_origin": DEMO}

        channels = self._channels(tenant, spec, owner, common)
        personal = channels[0]
        contacts = self._contacts(tenant, spec, channels, common, now)
        self._groups_of_contacts(common, contacts)
        self._rules(common)
        self._profile(common)
        self._conversations(common, personal, contacts, owner, now)
        self._zalo_groups(common, personal, spec, now)
        self._knowledge(common, spec)
        self._leads(common, personal, contacts, spec, now)
        if spec["paid"]:
            self._payment(common, spec, owner, now)

    def _channels(self, tenant, spec, owner, common) -> list[Channel]:
        """Kênh Zalo cá nhân (nick quản trị) + OA + Bot tùy theo gói."""
        personal = Channel.objects.create(
            **common,
            channel_type=ChannelType.ZALO_PERSONAL,
            name="Zalo cá nhân (thử)",
            status=Channel.Status.ACTIVE,
            connected_at=common["tenant"].created_at,
            config={
                "zalo_display_name": "Nick chủ tài khoản (thử)",
                "account_phone": "0900000001",
            },
        )
        # Chế độ auto chỉ bật sau khi có xác nhận rủi ro bằng văn bản (CLAUDE.md quy tắc 2).
        ChannelRiskAcknowledgement.objects.create(
            **common,
            channel=personal,
            acknowledged_by=owner,
            full_name=f"Chủ tài khoản thử ({spec['slug']})",
            statement_version=RISK_STATEMENT_VERSION,
            statement_text=RISK_STATEMENT_TEXT,
        )
        personal.refresh_from_db()
        personal.mode = ChannelMode.AUTO
        personal.save()

        out = [personal]
        extra = [
            (ChannelType.ZALO_OA, "Zalo OA (thử)", {"zalo_oa_id": "thu-oa"}),
            (ChannelType.ZALO_BOT, "Zalo Bot (thử)", {}),
        ]
        for channel_type, name, fields in extra[: max(0, spec["channels"] - 1)]:
            out.append(
                Channel.objects.create(
                    **common,
                    channel_type=channel_type,
                    name=name,
                    mode=ChannelMode.AUTO,
                    status=Channel.Status.ACTIVE,
                    **fields,
                )
            )
        return out

    def _contacts(self, tenant, spec, channels, common, now) -> list[Contact]:
        out = []
        for i in range(spec["contacts"]):
            name, relationship, permission = CONTACT_NAMES[i % len(CONTACT_NAMES)]
            channel = channels[i % len(channels)]
            out.append(
                Contact.objects.create(
                    **common,
                    channel=channel,
                    zalo_user_id=f"thu-{tenant.id}-u{i}",
                    display_name=f"{name} (thử)",
                    relationship_type=relationship,
                    reply_permission=permission,
                    consent_status=ConsentStatus.GRANTED,
                    consent_source=ConsentSource.ZALO_INBOUND,
                    consent_at=now,
                    has_messaged_first=True,
                    segment="b2b" if relationship == "customer" else "b2c",
                    owner_staff_ref=f"thu-staff-{tenant.id}",
                )
            )
        return out

    def _groups_of_contacts(self, common, contacts):
        customers = ContactGroup.objects.create(
            **common, name="Khách hàng (thử)", default_permission="need_approval"
        )
        friends = ContactGroup.objects.create(
            **common, name="Người quen (thử)", default_permission="auto_reply"
        )
        for contact in contacts:
            group = customers if contact.relationship_type == "customer" else friends
            group.contacts.add(contact)

    def _rules(self, common):
        PermissionRule.objects.create(
            **common,
            name="Giá / hợp đồng luôn cần duyệt (thử)",
            priority=100,
            keyword_triggers=["giá", "báo giá", "hợp đồng", "chuyển khoản"],
            action="need_approval",
        )

    def _profile(self, common):
        OwnerProfile.objects.create(
            **common,
            occupation="Chủ doanh nghiệp (thử)",
            expertise_areas=["bán hàng", "chăm sóc khách hàng"],
            topics_to_avoid=["chính trị"],
        )
        CommunicationStyle.objects.create(
            **common,
            formality_level=5,
            emoji_usage="sometimes",
            typical_greeting="Dạ em chào anh/chị",
            tone_by_relationship={"customer": "professional", "family": "warm"},
        )

    def _conversations(self, common, channel, contacts, owner, now):
        """Vài hội thoại: một tin chờ duyệt, một bản nháp chủ tự gửi, một hội thoại nóng."""
        tenant_id = common["tenant"].id
        for i, contact in enumerate(contacts[:3]):
            conversation = Conversation.objects.create(
                **common,
                channel=contact.channel,
                contact=contact,
                last_message_at=now - timedelta(minutes=5 * i),
                is_hot_lead=(i == 0),
                hot_lead_keyword="báo giá" if i == 0 else "",
                hot_lead_at=now if i == 0 else None,
            )
            inbound = Message.objects.create(
                **common,
                conversation=conversation,
                direction="inbound",
                content=(
                    "Cho mình xin báo giá gói dịch vụ với ạ."
                    if i == 0
                    else "Bên mình còn hỗ trợ cài đặt không?"
                ),
                zalo_message_id=f"thu-{tenant_id}-m{i}",
                zalo_timestamp=now - timedelta(minutes=5 * i),
                idempotency_key=f"thu-{tenant_id}-m{i}",
            )
            if i == 0:
                ApprovalQueue.objects.create(
                    **common,
                    conversation=conversation,
                    message=inbound,
                    contact=contact,
                    reasons=["sensitive:gia"],
                    ai_confidence=0.58,
                    proposed_response=(
                        "Dạ em gửi anh/chị bảng giá trong hôm nay ạ. Anh/chị cần cho bao nhiêu "
                        "người dùng ạ?"
                    ),
                    owner_staff_ref=contact.owner_staff_ref,
                    expires_at=now + timedelta(hours=24),
                )
            elif i == 1:
                PendingOwnerSend.objects.create(
                    **common,
                    channel=channel,
                    conversation=conversation,
                    reply_to=inbound,
                    draft_text="Dạ bên em có hỗ trợ cài đặt tận nơi ạ.",
                )
            else:
                Message.objects.create(
                    **common,
                    conversation=conversation,
                    direction="outbound",
                    content="Dạ em cảm ơn anh/chị đã nhắn tin ạ.",
                    is_ai_generated=True,
                    ai_confidence=0.91,
                    zalo_message_id=f"thu-{tenant_id}-m{i}-out",
                    zalo_timestamp=now,
                    idempotency_key=f"thu-{tenant_id}-m{i}-out",
                )
                conversation.human_takeover = True
                conversation.takeover_by = owner
                conversation.takeover_at = now
                conversation.takeover_until = now + timedelta(minutes=30)
                conversation.save()

    def _zalo_groups(self, common, channel, spec, now):
        tenant_id = common["tenant"].id
        for i in range(spec["groups"]):
            active = i < spec["active_groups"]
            group = ZaloGroup.objects.create(
                **common,
                channel=channel,
                zalo_group_id=f"thu-{tenant_id}-g{i}",
                name=f"{GROUP_NAMES[i % len(GROUP_NAMES)]} (thử)",
                status=GroupStatus.ACTIVE if active else GroupStatus.OFF,
                member_count=20 + i * 7,
                assistant_name="Trợ lý AI (thử)",
                enabled_at=now if active else None,
            )
            if not active:
                continue
            message = GroupMessage.objects.create(
                **common,
                group=group,
                direction=GroupMessage.Direction.INBOUND,
                zalo_msg_id=f"thu-{tenant_id}-gm{i}",
                from_zalo_uid=f"thu-{tenant_id}-member{i}",
                from_name="Học viên Mai (thử)",
                text="@Trợ lý cho em xin tài liệu buổi hôm qua với ạ",
                mentions_me=True,
                zalo_timestamp=now - timedelta(minutes=3),
                idempotency_key=f"thu-{tenant_id}-gm{i}",
            )
            GroupReplyDraft.objects.create(
                **common,
                group=group,
                trigger_message=message,
                draft_text="Dạ em gửi tài liệu buổi hôm qua trong nhóm ngay ạ.",
                mention_uid=message.from_zalo_uid,
                mention_name=message.from_name,
                status=GroupReplyDraft.Status.PENDING,
            )

    def _knowledge(self, common, spec):
        source = KnowledgeSource.objects.create(
            **common,
            name="Kho tài liệu thử",
            kind=SourceKind.UPLOAD,
            use_as_gifts=True,
            department="Kinh doanh",
            doc_count=spec["gift_docs"],
        )
        for i in range(spec["gift_docs"]):
            KnowledgeDoc.objects.create(
                **common,
                source=source,
                title=f"{GIFT_TITLES[i % len(GIFT_TITLES)]} (thử)",
                summary="Tài liệu giả lập để xem giao diện kho tri thức và kho quà.",
                text="Nội dung giả lập.",
                department="Kinh doanh",
                external_key=f"thu-doc-{i}",
                approved_as_gift=True,
            )

    def _leads(self, common, channel, contacts, spec, now):
        for i in range(spec["leads"]):
            contact = contacts[i % len(contacts)]
            CRSLead.objects.create(
                **common,
                channel=channel,
                contact=contact,
                phone=f"09000000{i:02d}",
                full_name=contact.display_name,
                company="Công ty giả lập",
                need_group="Đào tạo AI",
                summary="Khách để lại số sau khi hỏi báo giá (dữ liệu thử).",
                source="Zalo cá nhân",
                captured_at=now - timedelta(hours=i),
                status=CRSLead.Status.SENT if i % 2 == 0 else CRSLead.Status.PENDING,
                action=CRSLead.Action.CREATED,
                sent_at=now - timedelta(hours=i) if i % 2 == 0 else None,
            )

    def _payment(self, common, spec, owner, now):
        from common.limits import price_vnd

        PaymentOrder.objects.create(
            **common,
            order_code=f"THU{common['tenant'].id}{spec['tier'][:3].upper()}",
            sandbox=True,
            tier=spec["tier"],
            months=1,
            amount_vnd=price_vnd(spec["tier"]),
            status=PaymentOrder.Status.PAID,
            created_by=owner,
            response_code="0",
            response_message="Giao dịch thử thành công",
            confirmed_via="return",
            paid_at=now - timedelta(days=2),
            period_start=now - timedelta(days=2),
            period_end=now + timedelta(days=28),
        )

    # --- output ---------------------------------------------------------

    def _table(self, rows) -> str:
        lines = [
            "# TÀI KHOẢN THỬ ZALO AI (dữ liệu giả lập, không phải khách thật)",
            "",
            "Đăng nhập tại trang quản trị, mục `#/` sau khi đăng nhập bằng tên đăng nhập dưới đây.",
            "",
            "| Gói | Vai trò | Tên đăng nhập | Mật khẩu | Thấy được gì |",
            "| --- | --- | --- | --- | --- |",
        ]
        for row in rows:
            lines.append(
                f"| {row['tier']} | {row['role']} | `{row['login']}` | `{row['password']}` "
                f"| {row['sees']} |"
            )
        lines += [
            "",
            "Luồng mua / nâng gói: thanh gói ở đầu trang → **Cài đặt → Gói và thanh toán** "
            "(`#/plan`): gói hiện tại, hạn mức đã dùng, bảng so sánh 3 gói, nút nâng cấp "
            "(OnePay đang ở chế độ sandbox - cần thêm slug tenant vào BILLING_SANDBOX_TENANTS "
            "và BILLING_ENABLED=true mới bấm thanh toán thử được) và lịch sử thanh toán.",
            "",
            "Xóa sạch bộ thử: `python manage.py xoa_tai_khoan_thu`.",
        ]
        return "\n".join(lines)
