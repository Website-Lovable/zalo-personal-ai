import pytest


@pytest.mark.django_db  # the terms page reads the operator-set trial length
def test_legal_pages_keep_the_support_email_readable(client, settings):
    """Cloudflare's email obfuscation needs a script, and these pages ship script-src 'none',
    so the address must be wrapped in Cloudflare's opt-out or visitors read "[email protected]"
    (found live 30/12/2026)."""
    settings.SUPPORT_EMAIL = "hotro@example.test"
    for url in ("/dieu-khoan/", "/bao-mat/", "/landing/"):
        page = client.get(url).content.decode()
        assert "hotro@example.test" in page, url
        before = page.split("hotro@example.test")[0]
        assert before.rfind("<!--email_off-->") > before.rfind("<!--/email_off-->"), url
