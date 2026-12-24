"""Shared facts about the "tài khoản thử" set (see ``tao_tai_khoan_thu`` / ``xoa_tai_khoan_thu``).

The owner wants to see the customer-facing admin UI of each plan without borrowing a real
customer's login. So a small, clearly marked set of tenants exists for that:

- every tenant slug starts with :data:`SLUG_PREFIX` and carries ``settings["demo_account"] = True``;
- every business record they own is ``data_origin="demo"`` (CLAUDE.md rule 6), so it never mixes
  with a real customer's numbers;
- one command creates them and one command removes them again.

Nothing here touches an existing real tenant: both commands refuse any tenant that is not marked.
"""

from __future__ import annotations

#: Every trial tenant's slug starts with this.
SLUG_PREFIX = "thu-"

#: ``tenant.settings`` key that marks a tenant as part of this trial set.
MARKER = "demo_account"

#: Role -> the local part of its login, so a login reads ``chu@thu-pro.test``.
ROLE_LOGIN = {
    "owner": "chu",
    "admin": "quantri",
    "team_lead": "truongnhom",
    "staff": "nhanvien",
    "viewer": "chixem",
}

#: What each role sees in the admin UI, in the owner's words. Kept next to ``NAV`` in
#: ``dashboard/js/core.js`` (``min`` = lowest role that sees a menu item) and the ``read_role`` /
#: ``write_role`` of the viewsets: update both together.
ROLE_SEES = {
    "owner": (
        "Tất cả: Hôm nay, Việc cần làm, Hội thoại, Liên hệ, Khách để lại số, Thư viện AI, "
        "Kênh Zalo, Nhóm Zalo, Thống kê, Sức khỏe hệ thống, Cài đặt. Chỉ vai này đổi được "
        "gói/thanh toán, hồ sơ chủ, người dùng, xác nhận rủi ro Zalo cá nhân, KPI."
    ),
    "admin": (
        "Như chủ tài khoản trừ việc đổi gói/thanh toán, hồ sơ chủ, KPI và xác nhận rủi ro. "
        "Vẫn thêm/sửa được kênh Zalo, liên hệ, quy chế trả lời, người dùng."
    ),
    "team_lead": (
        "Các kênh được cấp: Hôm nay, Việc cần làm, Hội thoại, Liên hệ, Khách để lại số, "
        "Thư viện AI, Nhóm Zalo (duyệt và gửi), Thống kê, Cài đặt. "
        "Không thấy Kênh Zalo và Sức khỏe hệ thống."
    ),
    "staff": (
        "Các kênh được cấp: Hôm nay, Việc cần làm, Hội thoại, Liên hệ, Khách để lại số, "
        "Thư viện AI, Cài đặt. "
        "Không thấy Nhóm Zalo, Thống kê, Kênh Zalo, Sức khỏe hệ thống."
    ),
    "viewer": (
        "Chỉ xem: Hôm nay, Việc cần làm, Hội thoại, Liên hệ, Thư viện AI, Cài đặt. Duyệt/từ "
        "chối được bản nháp nhưng không sửa dữ liệu, không xem số điện thoại khách để lại."
    ),
}

#: The three trial tenants, one per plan, and how much demo data each gets so no screen is empty.
TRIAL_TENANTS = [
    {
        "tier": "basic",
        "slug": f"{SLUG_PREFIX}base",
        "name": "Khách thử · Gói Base",
        "channels": 1,
        "contacts": 3,
        "groups": 1,
        "active_groups": 1,
        "gift_docs": 2,
        "leads": 1,
        "paid": False,
    },
    {
        "tier": "pro",
        "slug": f"{SLUG_PREFIX}pro",
        "name": "Khách thử · Gói Pro",
        "channels": 2,
        "contacts": 6,
        "groups": 3,
        "active_groups": 2,
        "gift_docs": 5,
        "leads": 3,
        "paid": True,
    },
    {
        "tier": "enterprise",
        "slug": f"{SLUG_PREFIX}enterprise",
        "name": "Khách thử · Gói Enterprise",
        "channels": 3,
        "contacts": 9,
        "groups": 5,
        "active_groups": 4,
        "gift_docs": 8,
        "leads": 5,
        "paid": True,
    },
]

TRIAL_SLUGS = [t["slug"] for t in TRIAL_TENANTS]


def is_trial_tenant(tenant) -> bool:
    """True only for a tenant this set created: marked in settings *and* a ``thu-`` slug."""
    return bool((tenant.settings or {}).get(MARKER)) and tenant.slug.startswith(SLUG_PREFIX)


def login_for(slug: str, role: str) -> str:
    """``("thu-pro", "owner")`` -> ``chu@thu-pro.test`` (``.test`` never resolves, RFC 2606)."""
    return f"{ROLE_LOGIN[role]}@{slug}.test"
