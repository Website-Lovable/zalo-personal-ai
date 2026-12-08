"""Browser tests of the admin UI (V6.0). They need Playwright + Chromium, which the main test
job does not install: there they are skipped, and the CI job "ui" runs them.

Locally: ``pip install playwright && python -m playwright install chromium`` (or point
``PLAYWRIGHT_CHROMIUM_EXECUTABLE`` at an existing Chromium), then ``pytest tests/ui --no-cov``.
"""

import os

import pytest

# Playwright's sync API runs an event loop in this thread; the ORM calls the tests make
# between page actions are still plain synchronous calls.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

PASSWORD = "S3cure-pass-123"  # tests.factories.UserFactory


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright  # test module skips when not installed

    with sync_playwright() as pw:
        exe = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None
        browser = pw.chromium.launch(executable_path=exe)
        yield browser
        browser.close()


@pytest.fixture
def ui(browser, live_server):
    """Factory: ui(user, mobile=False) -> a logged-in page that records JavaScript errors."""
    contexts = []

    def open_as(user, mobile=False):
        opts = (
            {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True}
            if mobile
            else {"viewport": {"width": 1366, "height": 850}}
        )
        ctx = browser.new_context(**opts)
        contexts.append(ctx)
        page = ctx.new_page()
        page.js_errors = []
        page.on("pageerror", lambda e: page.js_errors.append(str(e)))
        page.base = live_server.url + "/app/"
        page.goto(page.base + "#/")
        page.fill("#username", user.username)
        page.fill("#password", PASSWORD)
        page.click("button[type=submit]")
        page.wait_for_selector("nav.nav")
        return page

    yield open_as
    for ctx in contexts:
        ctx.close()
