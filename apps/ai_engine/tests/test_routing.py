"""Cost plan 13/12/2026 (bộ não V5.10): model routing, thinking off on the fast model, shorter
history, format fix and group drafts on the fast model."""

import pytest
from django.test import override_settings

from apps.ai_engine import pipeline, routing, style
from apps.ai_engine.llm import LLMResult, LLMUsageInfo, MockProvider
from apps.ai_engine.llm.anthropic_provider import AnthropicProvider
from apps.ai_engine.prompt import build_prompt
from apps.memory.services import get_context
from tests.factories import MessageFactory

pytestmark = pytest.mark.django_db

FAST = "claude-haiku-5-5"
MAIN = "claude-sonnet-5-5"


def _call(llm):
    return llm.main.calls[0]


@override_settings(LLM_MODEL_MAIN=MAIN, LLM_MODEL_FAST=FAST)
def test_simple_chat_goes_to_fast_model_with_thinking_off(llm, inbound):
    run = pipeline.process_inbound_message(inbound("Dạ vâng, mai anh rảnh không ạ?").pk)
    call = _call(llm)
    assert call["model"] == FAST and call["thinking"] == "disabled"
    assert call["effort"] == "low" and call["max_tokens"] == 2000
    assert "model_fast" in run.reasons


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Làm cho chị bài thơ lục bát tặng mẹ nhé", "poem"),
        ("Sáng tác giúp em một bài hát", "song"),
        ("Thiết kế giúp anh cái poster khai trương", "design"),
        ("Hướng dẫn chi tiết từng bước giúp em", "long_ask"),
        ("Khoá học này giá bao nhiêu vậy?", "sensitive"),
        ("x" * 301, "long_message"),
    ],
)
@override_settings(LLM_MODEL_MAIN=MAIN, LLM_MODEL_FAST=FAST)
def test_hard_turns_go_to_main_model_at_low_effort(llm, inbound, text, reason):
    run = pipeline.process_inbound_message(inbound(text).pk)
    call = _call(llm)
    assert call["model"] == MAIN and call["thinking"] is None
    assert call["effort"] == "low" and call["max_tokens"] == 4000
    assert f"model_main:{reason}" in run.reasons


def test_photo_and_customer_lead_need_main_model():
    assert routing.needs_main("ok", relationship="friend", has_media=True) == "media"
    assert routing.needs_main("Em muốn đặt hàng luôn", relationship="customer", has_media=False)
    assert not routing.needs_main("Em muốn đặt hàng luôn", relationship="friend", has_media=False)
    assert not routing.needs_main("Gia đình em khoẻ ạ", relationship="friend", has_media=False)


@override_settings(LLM_MODEL_MAIN=MAIN, LLM_MODEL_FAST=FAST)
def test_non_text_message_goes_to_main_model(llm, conversation):
    message = MessageFactory(conversation=conversation, content="", message_type="location")
    pipeline.process_inbound_message(message.pk)
    assert _call(llm)["model"] == MAIN


@override_settings(LLM_MODEL_MAIN=MAIN, AI_MODEL_ROUTING_ENABLED=False)
def test_routing_off_keeps_everything_on_main_model(llm, inbound):
    run = pipeline.process_inbound_message(inbound("ok anh").pk)
    assert _call(llm)["model"] == MAIN and "model_main:routing_off" in run.reasons


class _RefusesFast(MockProvider):
    def generate(self, messages, system=None, max_tokens=1024, **kwargs):
        result = super().generate(messages, system, max_tokens, **kwargs)
        if kwargs.get("model") == FAST:
            return LLMResult("", FAST, "mock", "refusal", LLMUsageInfo(1, 0))
        return result


@override_settings(LLM_MODEL_MAIN=MAIN, LLM_MODEL_FAST=FAST)
def test_fast_refusal_is_answered_on_main_model(llm, inbound):
    llm.main = _RefusesFast(model="mock-main", canned_reply="Dạ em đây ạ.")
    run = pipeline.process_inbound_message(inbound("ok anh").pk)
    assert [c["model"] for c in llm.main.calls[:2]] == [FAST, MAIN]
    assert run.outcome == "sent"


@override_settings(AI_PROMPT_HISTORY_MESSAGES=4)
def test_prompt_keeps_only_latest_history(conversation):
    for i in range(10):
        direction = "inbound" if i % 2 == 0 else "outbound"
        MessageFactory(conversation=conversation, content=f"tin {i}", direction=direction)
    MessageFactory(conversation=conversation, content="tin cuối")
    prompt = build_prompt(conversation, get_context(conversation))
    text = "\n".join(m.content for m in prompt.messages)
    assert "tin 8" in text and "tin cuối" in text and "tin 6" not in text


@override_settings(LLM_MODEL_FAST=FAST)
def test_format_fix_uses_fast_model(tenant_a):
    provider = MockProvider(canned_json={"reply": "Dạ được ạ."})
    long_reply = "\n".join(f"Dòng {i} nè." for i in range(8))
    style.polish(long_reply, "{}", "chào", provider, tenant_a)
    assert provider.calls and provider.calls[0]["model"] == FAST
    assert provider.calls[0]["thinking"] == "disabled"


def test_anthropic_provider_sends_thinking_disabled():
    class Messages:
        def __init__(self):
            self.params = None

        def create(self, **params):
            self.params = params

            class Usage:
                input_tokens = output_tokens = 1

            class Response:
                content = []
                model = FAST
                stop_reason = "end_turn"
                usage = Usage()

            return Response()

    class Client:
        messages = Messages()

    client = Client()
    provider = AnthropicProvider(None, FAST, client=client)
    provider.generate([], effort="low", thinking="disabled")
    assert client.messages.params["thinking"] == {"type": "disabled"}
    provider.generate([], effort="low")
    assert "thinking" not in client.messages.params
