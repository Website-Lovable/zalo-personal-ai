"""Bổ sung V5.6 (08/12/2026, anh Sơn chose phương án A): owner knowledge first, cache, then a
cheap web lookup (Haiku 5.5, max 2 searches) with caps per contact, per day and per plan."""

from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest
from django.core.cache import cache
from django.utils import timezone

from apps.ai_engine import brain, knowledge, websearch
from apps.ai_engine.models import OwnerProfile
from apps.ai_engine.prompt import build_stable_prompt

pytestmark = pytest.mark.django_db

PAGE = """<html><head><title>Học viện AI Tăng Tốc</title><style>.x{}</style>
<script>var a=1;</script></head><body><nav>Trang chủ</nav>
<h1>Học viện AI</h1><p>Địa chỉ: 12 Láng Hạ, Hà Nội</p>
<p>Chủ tịch: Nguyễn Thế Sơn</p></body></html>"""


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


# --- brain rules ----------------------------------------------------------------------------


def test_version_and_owner_first_rule(tenant_a):
    prompt = build_stable_prompt(tenant_a)
    assert brain.version_at_least("V5.6")
    assert "the owner's own knowledge comes first" in prompt
    assert "search the web only for a public fact they do not give" in prompt


# --- tier 3: cheap model, 2 searches --------------------------------------------------------


def test_lookup_uses_cheap_model_and_two_searches(llm, tenant_a, settings):
    settings.AI_WEB_SEARCH_MODEL = "claude-haiku-5-5"
    settings.AI_WEB_SEARCH_MAX_USES = 2
    llm.reply()
    websearch.lookup(tenant_a, "Học viện AI địa chỉ")
    call = [c for c in llm.main.calls if "web_question" in c][0]
    assert call["model"] == "claude-haiku-5-5" and call["max_uses"] == 2


def test_anthropic_provider_sends_the_lookup_model():
    from apps.ai_engine.llm.anthropic_provider import AnthropicProvider

    calls = []

    class Messages:
        def create(self, **params):
            calls.append(params)
            usage = SimpleNamespace(
                input_tokens=1, output_tokens=1, cache_read_input_tokens=0,
                cache_creation_input_tokens=0,
            )  # fmt: skip
            text = SimpleNamespace(type="text", text="x", citations=None)
            return SimpleNamespace(
                content=[text], model=params["model"], stop_reason="end_turn", usage=usage,
                container=None,
            )  # fmt: skip

    provider = AnthropicProvider(
        None, "claude-sonnet-5-5", client=SimpleNamespace(messages=Messages())
    )
    answer = provider.search_web("q", system="s", model="claude-haiku-5-5")
    assert calls[0]["model"] == "claude-haiku-5-5"
    assert answer.result.model == "claude-haiku-5-5"
    provider.search_web("q", system="s")
    assert calls[1]["model"] == "claude-sonnet-5-5"


# --- tier 2: cache --------------------------------------------------------------------------


def test_cache_seconds_stable_vs_fresh(settings):
    settings.AI_WEB_SEARCH_CACHE_SECONDS = 7 * 24 * 3600
    settings.AI_WEB_SEARCH_FRESH_CACHE_SECONDS = 6 * 3600
    assert websearch.cache_seconds("Học viện AI địa chỉ chủ tịch") == 7 * 24 * 3600
    for q in ("giá vàng hôm nay", "Tỷ giá đô la", "thời tiết Hà Nội", "tin tức mới nhất AI"):
        assert websearch.cache_seconds(q) == 6 * 3600, q


def test_fresh_question_is_cached_short(llm, tenant_a, settings, monkeypatch):
    settings.AI_WEB_SEARCH_FRESH_CACHE_SECONDS = 123
    seen = {}
    real_set = cache.set

    def spy(key, value, timeout=None, **kw):
        if str(key).startswith("websearch:v2:"):
            seen["timeout"] = timeout
        return real_set(key, value, timeout=timeout, **kw)

    monkeypatch.setattr(websearch.cache, "set", spy)
    llm.reply()
    websearch.lookup(tenant_a, "giá vàng hôm nay")
    assert seen["timeout"] == 123


# --- caps -----------------------------------------------------------------------------------


def test_contact_daily_cap(llm, tenant_a, contact, settings):
    settings.AI_WEB_SEARCH_CONTACT_DAILY_LIMIT = 2
    llm.reply()
    assert websearch.lookup(tenant_a, "câu một", contact=contact) is not None
    assert websearch.lookup(tenant_a, "câu hai", contact=contact) is not None
    assert websearch.lookup(tenant_a, "câu ba", contact=contact) is None
    # Another contact (or a cached answer) still works.
    assert websearch.lookup(tenant_a, "câu một", contact=contact)["cached"] is True
    assert websearch.lookup(tenant_a, "câu bốn") is not None


def test_monthly_cap_by_plan(llm, tenant_a, settings):
    settings.AI_WEB_SEARCH_MONTHLY_LIMITS = {"basic": 1, "pro": 3}
    tenant_a.subscription_tier = "basic"
    llm.reply()
    assert websearch.monthly_limit(tenant_a) == 1
    assert websearch.lookup(tenant_a, "câu một") is not None
    assert websearch.lookup(tenant_a, "câu hai") is None
    tenant_a.subscription_tier = "pro"
    assert websearch.monthly_limit(tenant_a) == 3
    assert websearch.lookup(tenant_a, "câu hai") is not None
    tenant_a.subscription_tier = "enterprise"  # missing tier uses basic
    assert websearch.monthly_limit(tenant_a) == 1
    use = websearch.usage(tenant_a)
    assert use["month"] == 2 and use["today"] == 2


def test_refused_lookup_spends_nothing(llm, tenant_a, contact, settings):
    settings.AI_WEB_SEARCH_DAILY_LIMIT = 1
    llm.reply()
    websearch.lookup(tenant_a, "câu một")
    assert websearch.lookup(tenant_a, "câu hai", contact=contact) is None
    contact_key = websearch._budget_keys(tenant_a, contact)[0][0]
    assert cache.get(contact_key, 0) == 0


def test_pipeline_passes_contact(llm, conversation, inbound, settings):
    from apps.ai_engine import pipeline
    from apps.permissions import checker

    settings.AI_WEB_SEARCH_CONTACT_DAILY_LIMIT = 0
    inbound("Học viện AI ở đâu")
    llm.reply("Dạ", web_query="Học viện AI địa chỉ")
    decision = checker.Decision(action=checker.AUTO)
    pipeline.generate_draft(conversation, decision)
    assert "web_search_failed" in decision.reasons


# --- tier 1: the owner's website ------------------------------------------------------------


def test_html_to_text():
    text = knowledge.html_to_text(PAGE)
    assert text.startswith("Học viện AI Tăng Tốc")
    assert "12 Láng Hạ" in text and "Nguyễn Thế Sơn" in text
    assert "var a" not in text and ".x{}" not in text


class _Resp:
    def __init__(self, status=200, body=b"", location=None):
        self.status_code = status
        self._body = body
        self.headers = {"location": location} if location else {}
        self.is_redirect = location is not None
        self.encoding = "utf-8"

    def iter_bytes(self):
        yield self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Client:
    def __init__(self, responses):
        self.responses = responses
        self.urls = []

    def stream(self, method, url, headers=None):
        self.urls.append(url)
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def public_dns(monkeypatch):
    def fake(host, port, proto=0):
        ip = "10.0.0.5" if host == "internal.local" else "93.184.216.34"
        return [(2, 1, 6, "", (ip, 443))]

    monkeypatch.setattr(knowledge.socket, "getaddrinfo", fake)


def _client(monkeypatch, responses):
    client = _Client(responses)
    monkeypatch.setattr(knowledge.httpx, "Client", lambda **kw: client)
    return client


def test_fetch_follows_redirect_and_caps(monkeypatch, public_dns, settings):
    settings.AI_KNOWLEDGE_SITE_MAX_CHARS = 20
    client = _client(
        monkeypatch,
        [_Resp(301, location="/gioi-thieu"), _Resp(200, PAGE.encode())],
    )
    text = knowledge.fetch_text("https://aitangtoc.com")
    assert client.urls == ["https://aitangtoc.com", "https://aitangtoc.com/gioi-thieu"]
    assert len(text) == 20


@pytest.mark.parametrize("url", ["ftp://aitangtoc.com", "http://internal.local/admin", "https://"])
def test_fetch_refuses_non_public(url, monkeypatch, public_dns):
    _client(monkeypatch, [_Resp(200, PAGE.encode())])
    with pytest.raises(knowledge.FetchError):
        knowledge.fetch_text(url)


def test_fetch_refuses_redirect_to_private(monkeypatch, public_dns):
    _client(monkeypatch, [_Resp(302, location="http://internal.local/")])
    with pytest.raises(knowledge.FetchError):
        knowledge.fetch_text("https://aitangtoc.com")


def test_fetch_errors(monkeypatch, public_dns):
    _client(monkeypatch, [_Resp(404)])
    with pytest.raises(knowledge.FetchError, match="404"):
        knowledge.fetch_text("https://aitangtoc.com")
    _client(monkeypatch, [httpx.ConnectError("x")])
    with pytest.raises(knowledge.FetchError):
        knowledge.fetch_text("https://aitangtoc.com")
    _client(monkeypatch, [_Resp(200, b"<html><script>x</script></html>")])
    with pytest.raises(knowledge.FetchError):
        knowledge.fetch_text("https://aitangtoc.com")
    _client(monkeypatch, [_Resp(301, location="/a")] * 4)
    with pytest.raises(knowledge.FetchError):
        knowledge.fetch_text("https://aitangtoc.com")


def test_dns_failure(monkeypatch):
    def fail(*a, **kw):
        raise OSError("no")

    monkeypatch.setattr(knowledge.socket, "getaddrinfo", fail)
    with pytest.raises(knowledge.FetchError):
        knowledge.fetch_text("https://nowhere.invalid")


def test_refresh_saves_text_into_prompt(tenant_a, monkeypatch):
    profile = OwnerProfile.objects.create(tenant=tenant_a, knowledge_url="https://aitangtoc.com")
    monkeypatch.setattr(knowledge, "fetch_text", lambda url: "Học viện AI, 12 Láng Hạ")
    assert knowledge.refresh(profile) is True
    profile.refresh_from_db()
    assert profile.knowledge_site_text == "Học viện AI, 12 Láng Hạ"
    assert profile.knowledge_site_fetched_at and not profile.knowledge_site_error
    prompt = build_stable_prompt(tenant_a)
    assert "Trang web của chủ (https://aitangtoc.com" in prompt and "12 Láng Hạ" in prompt
    # Not due again for a week, unless forced.
    assert knowledge.refresh(profile) is False
    assert knowledge.refresh(profile, force=True) is True


def test_refresh_failure_keeps_last_text(tenant_a, monkeypatch):
    profile = OwnerProfile.objects.create(
        tenant=tenant_a,
        knowledge_url="https://aitangtoc.com",
        knowledge_site_text="bản cũ",
        knowledge_site_fetched_at=timezone.now() - timedelta(days=8),
    )

    def fail(url):
        raise knowledge.FetchError("không tải được trang")

    monkeypatch.setattr(knowledge, "fetch_text", fail)
    assert knowledge.refresh(profile) is False
    profile.refresh_from_db()
    assert profile.knowledge_site_text == "bản cũ"
    assert profile.knowledge_site_error == "không tải được trang"


def test_refresh_clears_when_url_removed(tenant_a):
    profile = OwnerProfile.objects.create(
        tenant=tenant_a, knowledge_site_text="cũ", knowledge_site_error="x"
    )
    assert knowledge.refresh(profile) is False
    profile.refresh_from_db()
    assert profile.knowledge_site_text == "" and profile.knowledge_site_error == ""
    assert knowledge.refresh(profile) is False  # nothing to clear


def test_refresh_all_task(tenant_a, tenant_b, monkeypatch):
    from apps.ai_engine.tasks import refresh_knowledge_sites, refresh_owner_site

    OwnerProfile.objects.create(tenant=tenant_a, knowledge_url="https://a.vn")
    other = OwnerProfile.objects.create(tenant=tenant_b)
    monkeypatch.setattr(knowledge, "fetch_text", lambda url: f"trang {url}")
    assert refresh_knowledge_sites() == 1
    assert OwnerProfile.objects.get(tenant=tenant_a).knowledge_site_text == "trang https://a.vn"
    assert OwnerProfile.objects.get(tenant=tenant_b).knowledge_site_text == ""
    assert refresh_owner_site(other.pk) is False
    assert refresh_owner_site(999999) is False


def test_saving_new_url_reads_it_now(
    client_a, tenant_a, monkeypatch, django_capture_on_commit_callbacks
):
    monkeypatch.setattr(knowledge, "fetch_text", lambda url: "Giới thiệu Học viện AI")
    with django_capture_on_commit_callbacks(execute=True):
        response = client_a.patch(
            "/api/ai/profile/", {"knowledge_url": "https://aitangtoc.com"}, format="json"
        )
    assert response.status_code == 200
    profile = OwnerProfile.objects.get(tenant=tenant_a)
    assert profile.knowledge_site_text == "Giới thiệu Học viện AI"
    # Read-only fields cannot be written through the API; same URL does not refetch.
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        client_a.patch(
            "/api/ai/profile/",
            {"knowledge_url": "https://aitangtoc.com", "knowledge_site_text": "giả"},
            format="json",
        )
    assert not callbacks
    assert OwnerProfile.objects.get(tenant=tenant_a).knowledge_site_text == (
        "Giới thiệu Học viện AI"
    )


# --- fixes after the real run on SONNGUYEN (08/12) ------------------------------------------


def test_researcher_is_told_its_search_budget(llm, tenant_a, settings):
    settings.AI_WEB_SEARCH_MAX_USES = 2
    llm.reply()
    websearch.lookup(tenant_a, "Chủ tịch nước Việt Nam hiện nay")
    system = [c for c in llm.main.calls if "web_question" in c][0]["system"]
    assert "at most 2 searches" in system
    assert "answer from the results you already have" in system


@pytest.mark.parametrize(
    "text",
    [
        "Không tìm thấy thông tin đáng tin cậy về câu hỏi này.",
        "Chưa tìm thấy địa chỉ.",
        "  ",
    ],
)
def test_not_found_has_no_sources_and_short_cache(llm, tenant_a, settings, monkeypatch, text):
    settings.AI_WEB_SEARCH_MISS_CACHE_SECONDS = 77
    timeouts = []
    real_set = cache.set

    def spy(key, value, timeout=None, **kw):
        if str(key).startswith("websearch:v2:"):
            timeouts.append(timeout)
        return real_set(key, value, timeout=timeout, **kw)

    monkeypatch.setattr(websearch.cache, "set", spy)
    llm.reply().canned_web = text
    found = websearch.lookup(tenant_a, "Học viện AI Tăng Tốc địa chỉ")
    assert found["text"] == websearch.NOT_FOUND and found["sources"] == []
    assert timeouts == [77]


def test_found_answer_keeps_sources(llm, tenant_a):
    llm.reply().canned_web = "Chủ tịch nước là ông Tô Lâm (theo mae.gov.vn)."
    found = websearch.lookup(tenant_a, "Chủ tịch nước Việt Nam hiện nay")
    assert found["sources"] and "Tô Lâm" in found["text"]
