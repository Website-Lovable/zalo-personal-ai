"""What a visitor reads before signing up must match what the app really sells."""

import pytest
from django.test import Client

from common.limits import plan_catalog

pytestmark = pytest.mark.django_db


def _html(url):
    r = Client().get(url)
    assert r.status_code == 200
    return r.content.decode()


def test_landing_shows_the_real_prices_and_limits(settings):
    settings.BILLING_PRICES_VND = {"basic": 0, "pro": 555000, "enterprise": 1234000}
    html = _html("/landing/")
    assert "555.000đ" in html and "1.234.000đ" in html
    for plan in plan_catalog():
        assert f"{plan['limits']['max_channels']} kênh Zalo" in html
    assert "example.com" not in html and "24/7" not in html and "1.200.000" not in html


def test_landing_offers_only_what_is_switched_on(settings):
    settings.SIGNUP_TRIAL_DAYS = 0
    settings.SUPPORT_EMAIL = ""
    html = _html("/landing/")
    assert "Dùng thử 1" not in html and "mailto:" not in html
    settings.SIGNUP_TRIAL_DAYS = 10
    settings.SUPPORT_EMAIL = "hotro@vidu.vn"
    html = _html("/landing/")
    assert "Dùng thử 10 ngày" in html and "mailto:hotro@vidu.vn" in html
    settings.SELF_SIGNUP_ENABLED = False
    assert "#/register" not in _html("/landing/")


@pytest.mark.parametrize("url", ["/dieu-khoan/", "/bao-mat/"])
def test_legal_pages_stay_marked_as_draft_until_approved(settings, url):
    settings.LEGAL_PAGES_APPROVED = False
    assert "bản dự thảo" in _html(url)
    settings.LEGAL_PAGES_APPROVED = True
    assert "bản dự thảo" not in _html(url)
