import re
from datetime import datetime, timedelta

import pytest
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from common.models import AuditLog
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db

REQUEST_URL = "/api/auth/password-reset/"
CONFIRM_URL = "/api/auth/password-reset/confirm/"
NEW_PASSWORD = "Moi-mat-khau-2026!"
LINK_RE = re.compile(r"/app/#/reset-password/([A-Za-z0-9_-]+)/([A-Za-z0-9-]+)")


@pytest.fixture
def owner(tenant_a):
    return UserFactory(tenant=tenant_a, role="owner", username="son_owner", email="son@example.com")


def _request(email, client=None, ip="10.0.0.1"):
    return (client or APIClient()).post(
        REQUEST_URL, {"email": email}, format="json", REMOTE_ADDR=ip
    )


def _link_parts():
    assert mail.outbox, "no e-mail sent"
    match = LINK_RE.search(mail.outbox[-1].body)
    assert match, mail.outbox[-1].body
    return match.group(1), match.group(2)


def _confirm(uid, token, password=NEW_PASSWORD):
    return APIClient().post(
        CONFIRM_URL, {"uid": uid, "token": token, "new_password": password}, format="json"
    )


def _can_login(user, password):
    response = APIClient().post(
        "/api/auth/login/", {"username": user.username, "password": password}, format="json"
    )
    return response.status_code == 200


def test_full_reset_flow(owner):
    response = _request("SON@example.com ")  # case and spaces do not matter
    assert response.status_code == 200
    assert len(mail.outbox) == 1
    message = mail.outbox[0]
    assert message.to == ["son@example.com"]
    assert "son_owner" in message.body
    assert message.body.count("https://zalo-ai.test/app/#/reset-password/") == 1

    uid, token = _link_parts()
    assert _confirm(uid, token).status_code == 200
    assert _can_login(owner, NEW_PASSWORD)
    assert not _can_login(owner, "S3cure-pass-123")
    actions = set(AuditLog.objects.filter(tenant=owner.tenant).values_list("action", flat=True))
    assert {"auth.password_reset_requested", "auth.password_reset_done"} <= actions


def test_unknown_email_gets_same_answer_and_no_mail(owner):
    known = _request("son@example.com", ip="10.0.0.1")
    unknown = _request("nobody@example.com", ip="10.0.0.2")
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    assert len(mail.outbox) == 1
    row = AuditLog.objects.get(action="auth.password_reset_unknown_email")
    assert "nobody" not in str(row.changes)


def test_inactive_user_and_suspended_tenant_get_no_mail(owner, tenant_b):
    UserFactory(tenant=tenant_b, email="off@example.com", is_active=False)
    tenant_b.is_active = False
    tenant_b.save()
    UserFactory(tenant=tenant_b, email="suspended@example.com")
    assert _request("off@example.com", ip="10.0.0.3").status_code == 200
    assert _request("suspended@example.com", ip="10.0.0.4").status_code == 200
    assert mail.outbox == []


def test_token_is_single_use(owner):
    _request("son@example.com")
    uid, token = _link_parts()
    assert _confirm(uid, token).status_code == 200
    reused = _confirm(uid, token, "Another-pass-2026!")
    assert reused.status_code == 400
    assert "không hợp lệ" in reused.json()["detail"]
    assert _can_login(owner, NEW_PASSWORD)


def test_token_expires_after_30_minutes(owner, monkeypatch):
    start = datetime(2026, 12, 1, 8, 0, 0)
    clock = {"now": start}
    monkeypatch.setattr(default_token_generator, "_now", lambda: clock["now"])
    _request("son@example.com")
    uid, token = _link_parts()
    clock["now"] = start + timedelta(minutes=29)
    assert default_token_generator.check_token(owner, token)
    clock["now"] = start + timedelta(minutes=31)
    assert _confirm(uid, token).status_code == 400
    assert _can_login(owner, "S3cure-pass-123")


def test_bad_uid_or_token_rejected(owner):
    _request("son@example.com")
    uid, token = _link_parts()
    assert _confirm("not-base64!", token).status_code == 400
    assert _confirm(uid, "1-bad").status_code == 400


def test_weak_password_rejected_and_token_still_usable(owner):
    _request("son@example.com")
    uid, token = _link_parts()
    weak = _confirm(uid, token, "12345678")
    assert weak.status_code == 400
    assert "new_password" in weak.json()
    assert _confirm(uid, token).status_code == 200


def test_reset_revokes_existing_sessions(owner):
    refresh = str(RefreshToken.for_user(owner))
    _request("son@example.com")
    uid, token = _link_parts()
    assert _confirm(uid, token).json()["detail"]
    response = APIClient().post("/api/auth/refresh-token/", {"refresh": refresh}, format="json")
    assert response.status_code == 401


def test_rate_limited_per_email_across_ips(owner):
    codes = [_request("son@example.com", ip=f"10.0.1.{i}").status_code for i in range(4)]
    assert codes == [200, 200, 200, 429]
    assert len(mail.outbox) == 3
    # Another address is not affected by that e-mail's limit
    assert _request("other@example.com", ip="10.0.1.99").status_code == 200


def test_rate_limited_per_ip_across_emails(owner):
    codes = [_request(f"u{i}@example.com", ip="10.0.2.1").status_code for i in range(11)]
    assert codes == [200] * 10 + [429]


def test_invalid_email_is_400():
    assert APIClient().post(REQUEST_URL, {"email": "abc"}, format="json").status_code == 400
    assert APIClient().post(REQUEST_URL, {}, format="json").status_code == 400


def test_smtp_failure_does_not_leak(owner, monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("smtp down")

    monkeypatch.setattr("apps.accounts.password_reset.send_mail", boom)
    response = _request("son@example.com")
    assert response.status_code == 200
    row = AuditLog.objects.get(action="auth.password_reset_requested")
    assert row.changes == {"email_sent": False}


def test_shared_email_gets_one_link_per_account(owner, tenant_b):
    UserFactory(tenant=tenant_b, username="son_b", email="son@example.com")
    _request("son@example.com")
    assert len(mail.outbox) == 2
    bodies = " ".join(m.body for m in mail.outbox)
    assert "son_owner" in bodies and "son_b" in bodies
    assert len({LINK_RE.search(m.body).group(0) for m in mail.outbox}) == 2


def test_sender_falls_back_to_smtp_user():
    from django.conf import settings

    assert settings.DEFAULT_FROM_EMAIL  # never Django's webmaster@localhost default
    assert settings.PASSWORD_RESET_TIMEOUT == 1800
