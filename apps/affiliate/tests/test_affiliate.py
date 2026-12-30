import csv
import io
from datetime import date, datetime, timedelta

import pytest
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Tenant
from apps.affiliate import services
from apps.affiliate.models import Commission, PayeeProfile, Referral, ReferralClick
from apps.billing import services as billing
from apps.billing.models import PlatformSetting, RevenueEntry
from conftest import auth_client
from tests.factories import TenantFactory, UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _on(settings):
    settings.SELF_SIGNUP_ENABLED = True
    settings.SIGNUP_EMAIL_VERIFICATION = False
    PlatformSetting.objects.create(pk=1, affiliate_enabled=True)


@pytest.fixture
def staff(db):
    return UserFactory(tenant=None, is_staff=True)


@pytest.fixture
def referrer(tenant_a):
    return UserFactory(tenant=tenant_a, email="gioi@a.vn", phone="0911111111")


def signup(ref, email="moi@b.vn", phone="0922222222", username="khachmoi"):
    response = APIClient().post(
        "/api/auth/register/",
        {
            "tenant_name": "Khách mới",
            "username": username,
            "email": email,
            "phone": phone,
            "password": "S3cure-pass-123",
            "accept_terms": True,
            "ref": ref,
        },
        format="json",
    )
    assert response.status_code == 201, response.data
    return Tenant.objects.get(pk=response.data["tenant"]["id"])


def pay(staff, tenant, amount=499_000):
    return billing.record_manual_payment(
        tenant, tier="pro", months=1, amount_vnd=amount, note="CK", actor=staff
    )


def test_code_is_readable_and_never_changes(referrer):
    client = auth_client(referrer)
    assert client.get("/api/affiliate/me/").data["code"] == ""
    code = client.post("/api/affiliate/me/").data["code"]
    assert len(code) == 7 and not set(code) & set("0O1IL")
    assert client.post("/api/affiliate/me/").data["code"] == code


def test_nothing_happens_while_switched_off(referrer):
    code = services.code_for(referrer)
    PlatformSetting.objects.filter(pk=1).update(affiliate_enabled=False)
    signup(code)
    APIClient().post("/api/affiliate/click/", {"code": code}, format="json")
    assert not Referral.objects.exists() and not ReferralClick.objects.exists()
    other = UserFactory()
    assert auth_client(other).post("/api/affiliate/me/").status_code == 400


def test_click_never_says_whether_a_code_exists(referrer):
    code = services.code_for(referrer)
    client = APIClient()
    answers = [
        client.post("/api/affiliate/click/", {"code": c}, format="json").data
        for c in (code.lower(), "ZZZZZZZ", "x", "")
    ]
    assert answers == [{"ok": True}] * 4
    assert ReferralClick.objects.count() == 1


def test_a_referred_payment_earns_ten_percent_before_vat(referrer, staff):
    tenant = signup(services.code_for(referrer).lower())
    pay(staff, tenant)
    row = Commission.objects.get()
    assert (row.base_vnd, row.amount_vnd) == (453_636, 45_363)
    assert row.due_at - row.created_at > timedelta(days=13, hours=23)
    assert row.payout_on.day == 15 and row.payout_on >= row.due_at.date()


@pytest.mark.parametrize(
    "paid, expected",
    [(datetime(2027, 1, 5), date(2027, 2, 15)), (datetime(2027, 1, 31), date(2027, 2, 15))],
)
def test_payout_is_the_15th_of_the_next_month(paid, expected):
    paid = timezone.make_aware(paid)
    assert services.payout_date(paid, paid + timedelta(days=14)) == expected


def test_payout_waits_for_the_refund_window(settings):
    paid = timezone.make_aware(datetime(2027, 1, 31))
    assert services.payout_date(paid, paid + timedelta(days=30)) == date(2027, 3, 15)


@pytest.mark.parametrize(
    "email, phone",
    [("Gioi+1@a.vn", "0933333333"), ("khac@b.vn", "+84911111111")],
)
def test_no_referring_yourself(referrer, email, phone):
    signup(services.code_for(referrer), email=email, phone=phone)
    assert not Referral.objects.exists()


def test_only_the_first_twelve_months_count(referrer, staff):
    tenant = signup(services.code_for(referrer))
    Referral.objects.update(created_at=timezone.now() - timedelta(days=367))
    pay(staff, tenant)
    assert not Commission.objects.exists()


def test_a_referrer_who_left_earns_nothing_new(referrer, staff):
    tenant = signup(services.code_for(referrer))
    pay(staff, tenant)
    referrer.is_active = False
    referrer.save()
    pay(staff, tenant)
    assert Commission.objects.count() == 1  # the old one stays


def test_refund_cancels_the_unpaid_commission(referrer, staff):
    tenant = signup(services.code_for(referrer))
    pay(staff, tenant)
    entry = RevenueEntry.objects.get()
    op = auth_client(staff)
    url = f"/api/operator/revenue/{entry.pk}/refund/"
    assert op.post(url, {"reason": "Khách hủy"}, format="json").status_code == 204
    assert op.post(url, {"reason": "lần nữa"}, format="json").status_code == 400
    assert services.status_of(Commission.objects.get()) == "void"
    assert op.get("/api/operator/revenue/").data["summary"]["total_vnd"] == 0


def test_pay_only_after_the_refund_window_and_export(referrer, staff):
    tenant = signup(services.code_for(referrer))
    pay(staff, tenant)
    row = Commission.objects.get()
    op = auth_client(staff)
    url = f"/api/operator/commissions/{row.pk}/pay/"
    assert op.post(url).status_code == 400
    Commission.objects.update(due_at=timezone.now(), payout_on=timezone.localdate())
    listed = op.get("/api/operator/commissions/?status=due").data
    assert listed["totals"]["due"] == row.amount_vnd and listed["results"][0]["payable"]
    assert op.post(url).status_code == 204
    assert op.post(url).status_code == 400
    assert (
        op.post(
            f"/api/operator/commissions/{row.pk}/void/", {"reason": "x"}, format="json"
        ).status_code
        == 400
    )
    rows = list(
        csv.reader(
            io.StringIO(op.get("/api/operator/commissions/export/").content.decode("utf-8-sig"))
        )
    )
    assert rows[1][0] == "paid"
    summary = auth_client(referrer).get("/api/affiliate/me/").data
    assert (summary["invited"], summary["bought"], summary["paid_vnd"]) == (1, 1, row.amount_vnd)


def test_payee_numbers_are_encrypted_and_private(referrer, tenant_b):
    body = {
        "full_name": "Nguyễn A",
        "tax_id": "001099012345",
        "bank_name": "ACB",
        "bank_account": "123456789",
        "account_holder": "NGUYEN A",
        "declared": True,
    }
    assert auth_client(referrer).put("/api/affiliate/payee/", body).status_code == 200
    with connection.cursor() as cursor:
        cursor.execute("SELECT tax_id, bank_account FROM affiliate_payeeprofile")
        stored = " ".join(cursor.fetchone())
    assert "001099012345" not in stored and "123456789" not in stored
    stranger = auth_client(UserFactory(tenant=tenant_b))
    assert stranger.get("/api/affiliate/payee/").data == {}
    assert PayeeProfile.objects.count() == 1


def test_nobody_sees_another_tenants_referrals(referrer, tenant_b, staff):
    tenant = signup(services.code_for(referrer))
    pay(staff, tenant)
    stranger = auth_client(UserFactory(tenant=tenant_b))
    data = stranger.get("/api/affiliate/me/").data
    assert (data["invited"], data["bought"], data["pending_vnd"]) == (0, 0, 0)
    colleague = auth_client(UserFactory(tenant=referrer.tenant))
    assert colleague.get("/api/affiliate/me/").data["invited"] == 0
    assert "moi@b.vn" not in str(auth_client(referrer).get("/api/affiliate/me/").data)
    assert stranger.get("/api/operator/commissions/").status_code == 403
    assert stranger.get("/api/operator/settings/").status_code == 403


def test_owner_switches_the_program_and_sets_the_trial_length(staff, owner_a):
    op = auth_client(staff)
    TenantFactory()
    response = op.patch(
        "/api/operator/settings/", {"trial_days": 30, "affiliate_enabled": False}, format="json"
    )
    assert response.data == {
        "trial_days": 30,
        "affiliate_enabled": False,
        "free_days": None,
        "free_for_existing": False,
    }
    assert APIClient().get("/api/auth/plans/").data["trial"]["days"] == 30
    assert auth_client(owner_a).get("/api/billing/status/").data["trial"]["days"] == 30
    assert auth_client(owner_a).patch("/api/operator/settings/", {}).status_code == 403
