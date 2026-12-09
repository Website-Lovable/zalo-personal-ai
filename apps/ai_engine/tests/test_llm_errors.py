"""09/12/2026: Phan Quỳnh's message went to "Cần người xử lý" with only "Lỗi gọi AI" because the
Anthropic credit was used up (HTTP 400 "credit balance is too low"). The real reason must reach
the owner, and passing errors are retried before a person has to step in."""

import anthropic
import httpx
import pytest
from django.core import mail

from apps.ai_engine import pipeline
from apps.ai_engine.llm import LLMError
from apps.ai_engine.llm.anthropic_provider import AnthropicProvider, api_error
from apps.ai_engine.models import AIReplyLog
from common.tasks import notify_llm_down
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db
Outcome = AIReplyLog.Outcome
REQUEST = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
CREDIT = "Your credit balance is too low to access the Anthropic API."


def _status_error(status: int, message: str) -> anthropic.APIStatusError:
    body = {"type": "error", "error": {"type": "invalid_request_error", "message": message}}
    response = httpx.Response(status, json=body, request=REQUEST)
    cls = {400: anthropic.BadRequestError, 429: anthropic.RateLimitError}.get(
        status, anthropic.APIStatusError
    )
    return cls(message, response=response, body=body)


@pytest.mark.parametrize(
    ("exc", "kind", "retryable"),
    [
        (_status_error(400, CREDIT), "billing", False),
        (_status_error(401, "invalid x-api-key"), "auth", False),
        (_status_error(404, "model: claude-x"), "model", False),
        (_status_error(400, "messages: field required"), "bad_request", False),
        (_status_error(429, "rate limited"), "rate_limit", True),
        (_status_error(529, "Overloaded"), "overloaded", True),
        (_status_error(500, "Internal"), "overloaded", True),
        (anthropic.APITimeoutError(request=REQUEST), "connection", True),
    ],
)
def test_api_error_keeps_reason(exc, kind, retryable):
    error = api_error(exc)
    assert (error.kind, error.retryable) == (kind, retryable)
    if kind == "billing":
        assert "credit balance is too low" in str(error) and "400" in str(error)


def test_provider_raises_classified_error():
    class Client:
        class messages:  # noqa: N801
            @staticmethod
            def create(**kwargs):
                raise _status_error(400, CREDIT)

    provider = AnthropicProvider(None, "claude-haiku-5-5", client=Client())
    with pytest.raises(LLMError) as caught:
        provider.generate([], max_tokens=10)
    assert caught.value.kind == "billing"


def test_missing_key_is_auth():
    with pytest.raises(LLMError) as caught:
        AnthropicProvider("", "claude-haiku-5-5")
    assert caught.value.kind == "auth"


def test_billing_error_goes_to_person_with_reason_and_no_retry(llm, inbound, monkeypatch):
    slept = []
    monkeypatch.setattr(pipeline.time, "sleep", slept.append)
    llm.error = LLMError(f"Anthropic API error 400: {CREDIT}", kind="billing")
    run = pipeline.process_inbound_message(inbound("Anh làm lĩnh vực sản xuất").pk)
    assert "llm_error" in run.reasons and "llm_error:billing" in run.reasons
    assert "credit balance" in run.error
    assert slept == []  # topping up takes a person; retrying only wastes time


def test_passing_error_is_retried_then_answered(llm, inbound, monkeypatch, settings):
    settings.AI_LLM_RETRY_DELAYS = "10,30"
    slept = []
    monkeypatch.setattr(pipeline.time, "sleep", slept.append)
    real = llm.main.generate
    calls = []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise LLMError("Anthropic API error 529: Overloaded", kind="overloaded", retryable=True)
        return real(*args, **kwargs)

    llm.main.generate = flaky
    run = pipeline.process_inbound_message(inbound("Chào em").pk)
    assert run.outcome == Outcome.SENT
    assert slept == [10]
    assert "llm_retried:1" in run.reasons and "llm_error" not in run.reasons


def test_retries_run_out_then_fallback(llm, inbound, monkeypatch, settings):
    settings.AI_LLM_RETRY_DELAYS = "1,2"
    slept = []
    monkeypatch.setattr(pipeline.time, "sleep", slept.append)
    llm.error = LLMError("Anthropic connection error", kind="connection", retryable=True)
    run = pipeline.process_inbound_message(inbound("Chào em").pk)
    assert slept == [1, 2]
    assert "llm_error:connection" in run.reasons and "llm_retried:2" in run.reasons


def test_newer_message_during_wait_supersedes(llm, inbound, monkeypatch, settings):
    settings.AI_LLM_RETRY_DELAYS = "5"
    first = inbound("Chào em")
    monkeypatch.setattr(pipeline.time, "sleep", lambda s: inbound("Em ơi"))
    llm.error = LLMError("Anthropic connection error", kind="connection", retryable=True)
    run = pipeline.process_inbound_message(first.pk)
    assert run.outcome == Outcome.SKIPPED and run.reasons == ["superseded"]


def test_billing_mail_tells_owner_to_top_up(tenant_a, settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    UserFactory(tenant=tenant_a, role="owner", email="owner@example.com")
    notify_llm_down(tenant_a.pk, "Anthropic API error 400: credit", "billing")
    assert "Hết tiền API Claude" in mail.outbox[-1].subject
    assert "console.anthropic.com/settings/billing" in mail.outbox[-1].body
