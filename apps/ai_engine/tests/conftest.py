import pytest

from apps.ai_engine.llm import MockProvider
from tests.factories import ChannelFactory, ContactFactory, ConversationFactory, MessageFactory


class LLMStub:
    """Swap the provider used by the pipeline / memory (main and fast)."""

    def __init__(self, monkeypatch):
        self.main = MockProvider(model="mock-main", canned_reply="Dạ em chào anh, em ghi nhận ạ.")
        self.fast = MockProvider(model="mock-fast")
        self.error = None

        def factory(kind="main", tenant=None):
            # `tenant` matches the real get_llm_provider() signature (28/12/2026, "kết nối AI
            # riêng của khách") but is ignored here: BYOK is covered by its own tests, not by
            # every test that uses this stub.
            if self.error is not None:
                raise self.error
            return self.fast if kind == "fast" else self.main

        def generate_with_fallback_stub(kind="main", tenant=None, messages=(), **kwargs):
            # Matches generate_with_fallback()'s signature (28/12/2026, Đợt C: call-time khóa
            # khách lỗi rơi về khóa chung) — this stub never has a tenant key configured, so it
            # always acts like the platform key, same as `factory` above.
            if self.error is not None:
                raise self.error
            provider = self.fast if kind == "fast" else self.main
            return provider.generate(messages, **kwargs), "platform"

        for target in (
            "apps.ai_engine.pipeline",
            "apps.memory.services",
            "apps.ai_engine.websearch",
        ):
            monkeypatch.setattr(f"{target}.get_llm_provider", factory)
        monkeypatch.setattr(
            "apps.ai_engine.pipeline.generate_with_fallback", generate_with_fallback_stub
        )

    def reply(self, text="Dạ em chào anh, em ghi nhận ạ.", **json_fields):
        self.main = MockProvider(model="mock-main", canned_reply=text, canned_json=json_fields)
        return self.main


@pytest.fixture
def llm(monkeypatch):
    return LLMStub(monkeypatch)


@pytest.fixture
def channel(tenant_a):
    return ChannelFactory(tenant=tenant_a, status="active", mode="auto")


@pytest.fixture
def contact(channel):
    return ContactFactory(
        channel=channel,
        reply_permission="auto_reply",
        relationship_type="friend",
        owner_staff_ref="staff-01",
    )


@pytest.fixture
def conversation(contact):
    return ConversationFactory(contact=contact)


@pytest.fixture
def inbound(conversation):
    def make(text="Chào anh, dạo này khỏe không?", **kwargs):
        return MessageFactory(conversation=conversation, content=text, **kwargs)

    return make
