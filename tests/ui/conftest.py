"""Browser tests of the admin UI (V6.0). They need Playwright + Chromium, which the main test
job does not install: there they are skipped, and the CI job "ui" runs them.

Locally: ``pip install playwright && python -m playwright install chromium`` (or point
``PLAYWRIGHT_CHROMIUM_EXECUTABLE`` at an existing Chromium), then set ``DATABASE_URL`` to a
Postgres database (as the "ui" CI job and docker-compose do) and run ``pytest tests/ui --no-cov``.

Why Postgres only (20/12/2026 audit): these tests hold open a real ``live_server`` (Django's
threaded WSGI test server, session-scoped — one instance serves every test in this directory)
while a real headless browser polls it. On SQLite (the ``DATABASE_URL``-less dev fallback, see
``config/settings/test.py``/root ``conftest.py``), SQLite allows only one writer at a time; the
live_server's request threads and the main thread's per-test ``transaction=True`` flush then
contend for that single write lock. Under load this can leave several threads blocked inside the
``sqlite3`` C extension at once — including, intermittently, the one running pytest-timeout's own
watchdog thread — so the run can stall for many minutes in a way that neither ``pytest-timeout``
nor an external ``timeout`` reliably interrupts. Postgres has no such single-writer lock, so the
same tests run in ~seconds there (confirmed: full suite, 1458/1458 passed, no stalls). Skipping
on SQLite turns that stall into a clear, instant skip instead of a hang.
"""

import os

import pytest
from django.conf import settings

# Playwright's sync API runs an event loop in this thread; the ORM calls the tests make
# between page actions are still plain synchronous calls.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

if settings.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3":
    collect_ignore_glob = ["*"]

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
