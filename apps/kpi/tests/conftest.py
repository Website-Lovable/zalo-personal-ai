import pytest

from apps.ai_engine.tests.conftest import LLMStub


@pytest.fixture
def llm(monkeypatch):
    return LLMStub(monkeypatch)
