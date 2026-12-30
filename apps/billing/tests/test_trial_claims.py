import importlib

import pytest
from django.apps import apps as django_apps

from apps.billing import trial, trial_claims
from apps.billing.models import TrialClaim
from tests.factories import TenantFactory, UserFactory

pytestmark = pytest.mark.django_db


def _tenant(email="ten@gmail.com", phone="0912 345 678"):
    tenant = TenantFactory()
    UserFactory(tenant=tenant, email=email, phone=phone)
    return tenant


@pytest.fixture(autouse=True)
def _trial_on(settings):
    settings.SIGNUP_TRIAL_DAYS = 14
    settings.SIGNUP_TRIAL_TIER = "pro"


def test_normalisation():
    assert trial_claims.normalize_email("T.E.N+x@GoogleMail.com") == "ten@gmail.com"
    assert trial_claims.normalize_email("a.b@cty.vn") == "a.b@cty.vn"
    assert trial_claims.normalize_phone("+84 912.345.678") == "0912345678"
    assert trial_claims.normalize_email("") == trial_claims.normalize_phone("123") == ""


@pytest.mark.parametrize(
    "email, phone",
    [("Ten+2@gmail.com", ""), ("khac@cty.vn", "+84912345678")],
)
def test_no_second_trial_after_the_account_is_deleted(email, phone):
    first = _tenant()
    trial.start(first)
    first.delete()
    again = _tenant(email=email, phone=phone)
    assert trial.state(again)["available"] is False
    with pytest.raises(trial.TrialNotAvailable, match="đã được dùng thử"):
        trial.start(again)


def test_somebody_else_still_gets_a_trial():
    trial.start(_tenant())
    assert trial.state(_tenant(email="moi@cty.vn", phone="0987000111"))["available"]


def test_only_a_hash_is_stored():
    trial.start(_tenant())
    stored = " ".join(TrialClaim.objects.values_list("digest", flat=True))
    assert TrialClaim.objects.count() == 2
    assert "gmail" not in stored and "0912345678" not in stored


def test_backfill_covers_trials_started_before():
    old = _tenant()
    old.settings = {"billing": {"trial_started_at": "2026-12-01T00:00:00+00:00"}}
    old.save()
    _tenant(email="chua@cty.vn", phone="")
    migration = importlib.import_module("apps.billing.migrations.0004_backfill_trialclaim")
    migration.backfill(django_apps, None)
    assert TrialClaim.objects.count() == 2
