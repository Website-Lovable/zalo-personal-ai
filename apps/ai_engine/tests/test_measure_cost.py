"""measure_llm_cost: routes the sample cases, prices them, keeps to the budget (mock model)."""

from io import StringIO

import pytest
from django.core.management import call_command
from django.test import override_settings

from apps.ai_engine.llm import LLMResult, LLMUsageInfo, MockProvider
from apps.ai_engine.management.commands import measure_llm_cost as cmd

pytestmark = pytest.mark.django_db


class _Priced(MockProvider):
    def generate(self, messages, system=None, max_tokens=1024, **kwargs):
        super().generate(messages, system, max_tokens, **kwargs)
        stop = (
            "refusal"
            if messages[0].content == "Ai vậy ạ?" and "haiku" in kwargs["model"]
            else "end_turn"
        )
        return LLMResult("{}", kwargs["model"], "mock", stop, LLMUsageInfo(1000, 200, 10000, 0))


def _run(monkeypatch, *args):
    provider = _Priced()
    monkeypatch.setattr(cmd, "get_llm_provider", lambda kind="main": provider)
    out = StringIO()
    call_command("measure_llm_cost", *args, stdout=out)
    return provider, out.getvalue()


@override_settings(LLM_MODEL_MAIN="claude-sonnet-5-5", LLM_MODEL_FAST="claude-haiku-5-5")
def test_compare_runs_new_and_old(monkeypatch, tenant_a):
    provider, out = _run(monkeypatch, "--compare", "--budget", "10")
    assert "Routing: 19/28 cases on the fast model" in out
    assert "new: $" in out and "old: $" in out
    old = [c for c in provider.calls if c["effort"] == "medium"]
    assert len(old) == len(cmd.CASES) and all(c["max_tokens"] == 8000 for c in old)


@override_settings(LLM_MODEL_MAIN="claude-sonnet-5-5", LLM_MODEL_FAST="claude-haiku-5-5")
def test_budget_stops_the_run(monkeypatch, tenant_a):
    provider, out = _run(monkeypatch, "--budget", "0.01")
    assert "Budget reached" in out and len(provider.calls) < len(cmd.CASES)


def test_cost_uses_model_prices():
    result = LLMResult("", "claude-haiku-5-5", "x", "end_turn", LLMUsageInfo(1_000_000, 0, 0, 0))
    assert cmd.cost(result) == pytest.approx(0.10)
    assert cmd.cost(LLMResult("", "mock", "x", "end_turn", LLMUsageInfo(5, 5, 0, 0))) == 0.0
