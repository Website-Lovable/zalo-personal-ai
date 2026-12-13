"""Bổ sung V5.5 (08/12/2026): the AI looks public facts up on the web by itself."""

from types import SimpleNamespace

import pytest
from django.core.cache import cache

from apps.ai_engine import brain, pipeline, websearch
from apps.ai_engine.llm.anthropic_provider import WEB_SEARCH_TOOL, AnthropicProvider
from apps.ai_engine.llm.base import LLMError
from apps.ai_engine.models import LLMUsage
from apps.ai_engine.prompt import REPLY_SCHEMA, build_stable_prompt
from apps.permissions import checker

pytestmark = pytest.mark.django_db

QUESTION = "Học viện AI ở đâu vậy nhỉ ai là chủ tịch ai là giám đốc kinh doanh thế"
QUERY = "Học viện AI địa chỉ chủ tịch giám đốc kinh doanh"


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


def _draft(conversation):
    decision = checker.Decision(action=checker.AUTO)
    return pipeline.generate_draft(conversation, decision), decision


def test_rules_and_schema(tenant_a):
    prompt = build_stable_prompt(tenant_a)
    assert "Bổ sung V5.5-V5.6. Looking public facts up on the web" in prompt
    assert "look it up yourself" in prompt
    assert "Never put anything private in 'web_query'" in prompt
    assert "web_query" in REPLY_SCHEMA["required"]
    assert brain.version_at_least("V5.6")  # V5.6 builds on V5.5


def test_rules_off_when_disabled(tenant_a, settings):
    settings.AI_WEB_SEARCH_ENABLED = False
    assert "look it up yourself" not in build_stable_prompt(tenant_a)


def test_model_query_runs_lookup_and_second_pass(llm, conversation, inbound):
    inbound(QUESTION)
    main = llm.reply("Dạ để con xem", web_query=QUERY)
    main.canned_web = "Học viện AI ở Hà Nội (nguồn: trang chính thức)."
    draft, decision = _draft(conversation)
    assert "web_search" in decision.reasons
    web = [c for c in main.calls if "web_question" in c]
    assert len(web) == 1 and web[0]["web_question"].startswith(QUERY)
    assert "Who is asking" in web[0]["web_question"]
    replies = [c for c in main.calls if "json_schema" in c]
    assert len(replies) == 2
    second = replies[1]["system"]
    assert "## Web lookup (bộ não V5.5)" in second
    assert "Học viện AI ở Hà Nội" in second and "https://example.com/nguon" in second
    purposes = set(LLMUsage.objects.values_list("purpose", flat=True))
    assert {"reply", "web_search", "reply_web"} <= purposes
    assert draft.draft


def test_no_query_no_lookup(llm, conversation, inbound):
    inbound("Chào con")
    main = llm.reply("Dạ con chào bố")
    _draft(conversation)
    assert not [c for c in main.calls if "web_question" in c]
    assert len([c for c in main.calls if "json_schema" in c]) == 1


def test_lookup_is_cached(llm, conversation, inbound, tenant_a):
    llm.reply()
    first = websearch.lookup(tenant_a, QUERY)
    second = websearch.lookup(tenant_a, QUERY)
    assert first["cached"] is False and second["cached"] is True
    assert len([c for c in llm.main.calls if "web_question" in c]) == 1


def test_daily_cap(llm, tenant_a, settings):
    settings.AI_WEB_SEARCH_DAILY_LIMIT = 1
    llm.reply()
    assert websearch.lookup(tenant_a, "câu một") is not None
    assert websearch.lookup(tenant_a, "câu hai") is None


def test_failed_lookup_still_answers_without_guessing(llm, conversation, inbound, monkeypatch):
    inbound(QUESTION)
    main = llm.reply("Dạ để con xem", web_query=QUERY)

    def boom(*args, **kwargs):
        raise LLMError("down")

    monkeypatch.setattr(main, "search_web", boom)
    _, decision = _draft(conversation)
    assert "web_search_failed" in decision.reasons
    second = [c for c in main.calls if "json_schema" in c][1]["system"]
    assert "not available right now" in second and "never guess" in second


def test_disabled_skips_lookup(llm, conversation, inbound, settings):
    settings.AI_WEB_SEARCH_ENABLED = False
    inbound(QUESTION)
    main = llm.reply("Dạ", web_query=QUERY)
    _draft(conversation)
    assert not [c for c in main.calls if "web_question" in c]


def test_query_is_masked():
    q = websearch.clean_query("số   0912345678 của ai, mail a@b.vn")
    assert "0912345678" not in q and "a@b.vn" not in q and "  " not in q


def test_claim_without_source_is_not_kept(tenant_a, monkeypatch):
    from apps.ai_engine.llm.base import WebAnswer

    class NoSource:
        def search_web(self, question, **kwargs):
            return WebAnswer("Chủ tịch là ông X", (), 1, None)

    monkeypatch.setattr(websearch, "get_llm_provider", lambda kind="main": NoSource())
    assert websearch.lookup(tenant_a, QUERY)["text"] == websearch.NOT_FOUND


# --- Anthropic provider ---------------------------------------------------------------------


def _block(kind, **kw):
    return SimpleNamespace(type=kind, **kw)


def _response(content, stop="end_turn", container=None):
    usage = SimpleNamespace(
        input_tokens=10, output_tokens=5, cache_read_input_tokens=0, cache_creation_input_tokens=0
    )
    return SimpleNamespace(
        content=content,
        model="claude-sonnet-5-5",
        stop_reason=stop,
        usage=usage,
        container=container,
    )


class _Messages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, **params):
        self.calls.append(params)
        return self.responses.pop(0)


def test_anthropic_search_web_resumes_pause_and_collects_sources():
    paused = _response(
        [_block("server_tool_use", id="s1", name="web_search", input={"query": QUERY})],
        stop="pause_turn",
        container=SimpleNamespace(id="cont_1"),
    )
    done = _response(
        [
            _block(
                "web_search_tool_result",
                content=[_block("web_search_result", url="https://hocvienai.vn", title="HV AI")],
            ),
            _block(
                "text",
                text="Học viện AI ở Hà Nội.",
                citations=[SimpleNamespace(url="https://hocvienai.vn/lien-he", title="Liên hệ")],
            ),
        ]
    )
    messages = _Messages([paused, done])
    provider = AnthropicProvider(
        None, "claude-sonnet-5-5", client=SimpleNamespace(messages=messages)
    )
    answer = provider.search_web(QUERY, system="sys", max_uses=2)
    assert answer.text == "Học viện AI ở Hà Nội."
    assert [s.url for s in answer.sources] == ["https://hocvienai.vn/lien-he"]
    assert answer.searches == 1 and answer.result.usage.input_tokens == 20
    first, second = messages.calls
    tool = first["tools"][0]
    assert tool["type"] == WEB_SEARCH_TOOL and tool["max_uses"] == 2
    assert tool["user_location"] == {"type": "approximate", "timezone": "Asia/Ho_Chi_Minh"}
    assert "container" not in first and second["container"] == "cont_1"
    assert second["messages"][-1]["role"] == "assistant"


def test_anthropic_search_web_uses_result_pages_without_citations():
    done = _response(
        [
            _block(
                "web_search_tool_result",
                content=[_block("web_search_result", url="https://a.vn", title="A")],
            ),
            _block("text", text="Thông tin.", citations=None),
        ]
    )
    provider = AnthropicProvider(None, "m", client=SimpleNamespace(messages=_Messages([done])))
    assert [s.url for s in provider.search_web("q", system="s").sources] == ["https://a.vn"]


def test_anthropic_search_web_maps_api_errors():
    import anthropic
    import httpx2 as httpx

    class Broken:
        def create(self, **params):
            raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://x"))

    provider = AnthropicProvider(None, "m", client=SimpleNamespace(messages=Broken()))
    with pytest.raises(LLMError):
        provider.search_web("q", system="s")


def test_owner_context_names_owner_and_work(tenant_a):
    from apps.ai_engine.models import OwnerProfile

    OwnerProfile.objects.update_or_create(
        tenant=tenant_a,
        defaults={"owner_name": "Nguyễn Thế Sơn", "occupation": "GĐKD Học viện AI"},
    )
    assert websearch.owner_context(tenant_a) == "Nguyễn Thế Sơn, GĐKD Học viện AI"
