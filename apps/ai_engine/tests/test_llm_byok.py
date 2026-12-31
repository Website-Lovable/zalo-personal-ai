"""'Kết nối AI riêng của khách' (28/12/2026): khách tự cắm khóa API riêng (Anthropic/OpenAI/
cổng tương thích OpenAI) thay cho khóa chung của nền tảng. Lựa chọn kỹ thuật, không đổi giá gói
(anh Sơn chốt 28/12/2026). Xem bộ nhớ dự án zalo-byok-llm-design."""

import httpx
import openai
import pytest

from apps.ai_engine.llm import LLMError, LLMMessage, MockProvider, build_provider, get_llm_provider
from apps.ai_engine.llm.openai_provider import OpenAIProvider, api_error
from apps.ai_engine.models import TenantLLMConfig
from common.fields import decrypt_value

pytestmark = pytest.mark.django_db


class _Choice:
    def __init__(self, content, finish_reason="stop"):
        self.message = type("M", (), {"content": content})()
        self.finish_reason = finish_reason


class _Usage:
    def __init__(self, prompt=10, completion=5):
        self.prompt_tokens = prompt
        self.completion_tokens = completion
        self.prompt_tokens_details = None


class _Response:
    def __init__(self, text, model="gpt-5.1"):
        self.choices = [_Choice(text)]
        self.usage = _Usage()
        self.model = model


class _FakeChatCompletions:
    def __init__(self, handler):
        self._handler = handler

    def create(self, **kwargs):
        return self._handler(kwargs)


class _FakeClient:
    def __init__(self, handler):
        self.chat = type("Chat", (), {"completions": _FakeChatCompletions(handler)})()


def _provider_with(handler) -> OpenAIProvider:
    return OpenAIProvider(None, "gpt-5.1", client=_FakeClient(handler))


REQUEST = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")


def _status_error(status: int, message: str, code: str = "") -> openai.APIStatusError:
    request = REQUEST
    body = {"error": {"message": message, "code": code}}
    response = httpx.Response(status, json=body, request=request)
    cls = {
        400: openai.BadRequestError,
        401: openai.AuthenticationError,
        403: openai.PermissionDeniedError,
        404: openai.NotFoundError,
        429: openai.RateLimitError,
        500: openai.InternalServerError,
    }.get(status, openai.APIStatusError)
    return cls(message, response=response, body=body)


# --- OpenAIProvider --------------------------------------------------------------------------


def test_openai_provider_request_and_response():
    seen = {}

    def handler(kwargs):
        seen.update(kwargs)
        return _Response("Dạ vâng ạ.")

    provider = _provider_with(handler)
    result = provider.generate(
        [LLMMessage(role="user", content="Chào")], system="Bạn là trợ lý.", max_tokens=50
    )
    assert result.text == "Dạ vâng ạ." and result.provider == "openai" and result.model == "gpt-5.1"
    assert result.usage.input_tokens == 10 and result.usage.output_tokens == 5
    assert seen["messages"][0] == {"role": "system", "content": "Bạn là trợ lý."}
    assert seen["max_completion_tokens"] == 50


def test_openai_provider_compatible_endpoint_changes_name():
    provider = OpenAIProvider(
        "k", "llama-x", base_url="https://openrouter.ai/api/v1", client=_FakeClient(lambda k: None)
    )
    assert provider.name == "openai_compatible"


def test_openai_provider_json_schema_sent():
    seen = {}

    def handler(kwargs):
        seen.update(kwargs)
        return _Response("{}")

    provider = _provider_with(handler)
    provider.generate([LLMMessage(role="user", content="x")], json_schema={"type": "object"})
    assert seen["response_format"]["json_schema"]["schema"] == {"type": "object"}


def test_openai_provider_needs_key():
    with pytest.raises(LLMError) as caught:
        OpenAIProvider("", "gpt-5.1")
    assert caught.value.kind == "auth"


@pytest.mark.parametrize(
    ("exc", "kind", "retryable"),
    [
        (_status_error(401, "Incorrect API key"), "auth", False),
        (_status_error(403, "forbidden"), "auth", False),
        (_status_error(404, "model not found"), "model", False),
        (_status_error(429, "rate limited"), "rate_limit", True),
        (_status_error(500, "server error"), "overloaded", True),
        (_status_error(400, "bad request"), "bad_request", False),
        (
            _status_error(429, "You exceeded your current quota", code="insufficient_quota"),
            "billing",
            False,
        ),
        (openai.APITimeoutError(request=REQUEST), "connection", True),
    ],
)
def test_api_error_keeps_reason(exc, kind, retryable):
    error = api_error(exc)
    assert (error.kind, error.retryable) == (kind, retryable)


def test_provider_raises_classified_error():
    def handler(kwargs):
        raise _status_error(401, "Incorrect API key provided")

    provider = _provider_with(handler)
    with pytest.raises(LLMError) as caught:
        provider.generate([LLMMessage(role="user", content="x")])
    assert caught.value.kind == "auth"


# --- build_provider / factory -----------------------------------------------------------------


def test_build_provider_anthropic_and_openai():
    assert build_provider(TenantLLMConfig.Provider.OPENAI, "sk-x").name == "openai"
    with pytest.raises(LLMError):
        build_provider(TenantLLMConfig.Provider.ANTHROPIC, "")  # missing key -> auth


def test_build_provider_compatible_needs_base_url_and_model():
    with pytest.raises(LLMError) as caught:
        build_provider(TenantLLMConfig.Provider.OPENAI_COMPATIBLE, "k")
    assert caught.value.kind == "bad_request"
    provider = build_provider(
        TenantLLMConfig.Provider.OPENAI_COMPATIBLE, "k", base_url="https://x/v1", model_name="m"
    )
    assert provider.name == "openai_compatible"


def test_build_provider_rejects_not_yet_supported():
    with pytest.raises(LLMError) as caught:
        build_provider("gemini", "k")
    assert caught.value.kind == "bad_request"


def test_get_llm_provider_uses_tenant_key_when_enabled(tenant_a, settings):
    settings.LLM_PROVIDER = "mock"
    TenantLLMConfig.objects.create(
        tenant=tenant_a, provider=TenantLLMConfig.Provider.OPENAI, enabled=True, api_key="sk-x"
    )
    provider = get_llm_provider("main", tenant=tenant_a)
    assert isinstance(provider, OpenAIProvider)


def test_get_llm_provider_falls_back_when_disabled(tenant_a, settings):
    settings.LLM_PROVIDER = "mock"
    TenantLLMConfig.objects.create(
        tenant=tenant_a, provider=TenantLLMConfig.Provider.OPENAI, enabled=False, api_key="sk-x"
    )
    assert isinstance(get_llm_provider("main", tenant=tenant_a), MockProvider)


def test_get_llm_provider_falls_back_when_config_cannot_build(tenant_a, settings):
    settings.LLM_PROVIDER = "mock"
    # enabled nhưng thiếu base_url/model_name cho cổng tương thích -> build_provider lỗi -> rơi
    # về khóa chung thay vì làm vỡ cả lượt trả lời (28/12/2026, mục 4.3 thiết kế).
    TenantLLMConfig.objects.create(
        tenant=tenant_a,
        provider=TenantLLMConfig.Provider.OPENAI_COMPATIBLE,
        enabled=True,
        api_key="sk-x",
    )
    assert isinstance(get_llm_provider("main", tenant=tenant_a), MockProvider)


def test_get_llm_provider_no_tenant_arg_keeps_old_behaviour(settings):
    settings.LLM_PROVIDER = "mock"
    assert isinstance(get_llm_provider("main"), MockProvider)


def test_get_llm_provider_tags_key_source(tenant_a, settings):
    settings.LLM_PROVIDER = "mock"
    TenantLLMConfig.objects.create(
        tenant=tenant_a, provider=TenantLLMConfig.Provider.OPENAI, enabled=True, api_key="sk-x"
    )
    assert get_llm_provider("main", tenant=tenant_a).key_source == "tenant"
    assert get_llm_provider("main", tenant=None).key_source == "platform"


# --- generate_with_fallback: call-time khóa khách lỗi vẫn rơi về khóa chung (Đợt C) ----------


def test_generate_with_fallback_uses_tenant_key_when_it_works(tenant_a, settings):
    settings.LLM_PROVIDER = "mock"
    TenantLLMConfig.objects.create(
        tenant=tenant_a, provider=TenantLLMConfig.Provider.OPENAI, enabled=True, api_key="sk-x"
    )
    provider = _provider_with(lambda kwargs: _Response("Dạ vâng ạ."))
    import apps.ai_engine.llm as llm_module

    original = llm_module.build_tenant_provider
    llm_module.build_tenant_provider = lambda config: provider
    try:
        result, key_source = llm_module.generate_with_fallback(
            "main", tenant_a, [LLMMessage("user", "chào")]
        )
    finally:
        llm_module.build_tenant_provider = original
    assert key_source == "tenant"
    assert result.text == "Dạ vâng ạ."


def test_generate_with_fallback_falls_back_on_call_time_error(tenant_a, settings):
    """Khóa khách build được nhưng gọi thật thì lỗi (sai khóa/hết tiền) -> rơi về khóa chung,
    lượt đó vẫn tính vào trần của khách (key_source="platform", quyết định anh Sơn #3)."""
    settings.LLM_PROVIDER = "mock"
    TenantLLMConfig.objects.create(
        tenant=tenant_a, provider=TenantLLMConfig.Provider.OPENAI, enabled=True, api_key="sk-bad"
    )

    def _broken(kwargs):
        raise openai.AuthenticationError(
            "invalid key", response=httpx.Response(401, request=REQUEST), body=None
        )

    provider = _provider_with(_broken)
    import apps.ai_engine.llm as llm_module

    original = llm_module.build_tenant_provider
    llm_module.build_tenant_provider = lambda config: provider
    try:
        result, key_source = llm_module.generate_with_fallback(
            "main", tenant_a, [LLMMessage("user", "chào")]
        )
    finally:
        llm_module.build_tenant_provider = original
    assert key_source == "platform"
    assert result.model.startswith("mock-")


def test_generate_with_fallback_falls_back_on_build_time_error(tenant_a, settings):
    settings.LLM_PROVIDER = "mock"
    TenantLLMConfig.objects.create(
        tenant=tenant_a,
        provider=TenantLLMConfig.Provider.OPENAI_COMPATIBLE,
        enabled=True,
        api_key="sk-x",
    )
    import apps.ai_engine.llm as llm_module

    result, key_source = llm_module.generate_with_fallback(
        "main", tenant_a, [LLMMessage("user", "chào")]
    )
    assert key_source == "platform"
    assert result.model.startswith("mock-")


def test_generate_with_fallback_no_tenant_uses_platform(settings):
    settings.LLM_PROVIDER = "mock"
    import apps.ai_engine.llm as llm_module

    result, key_source = llm_module.generate_with_fallback(
        "main", None, [LLMMessage("user", "chào")]
    )
    assert key_source == "platform"
    assert result.model.startswith("mock-")


# --- model: encryption at rest ------------------------------------------------------------


def test_api_key_encrypted_at_rest(tenant_a):
    from django.db import connection

    config = TenantLLMConfig.objects.create(
        tenant=tenant_a, provider=TenantLLMConfig.Provider.OPENAI, api_key="sk-secret-123"
    )
    with connection.cursor() as cursor:
        # .raw()/the ORM both decrypt on the way out (EncryptedTextField.from_db_value), so a
        # plain cursor is the only way to see what is actually stored on disk.
        cursor.execute("SELECT api_key FROM ai_engine_tenantllmconfig WHERE id = %s", [config.pk])
        stored = cursor.fetchone()[0]
    assert stored != "sk-secret-123" and stored.startswith("enc$")
    assert decrypt_value(stored) == "sk-secret-123"
    assert TenantLLMConfig.objects.get(pk=config.pk).api_key == "sk-secret-123"


# --- API: cấu hình + "Kiểm tra kết nối" -----------------------------------------------------


def test_config_view_get_put_masks_key(client_a):
    response = client_a.get("/api/ai/llm-config/")
    assert response.status_code == 200
    assert response.json()["provider"] == "anthropic" and response.json()["has_api_key"] is False

    response = client_a.patch(
        "/api/ai/llm-config/",
        {"provider": "openai", "api_key": "sk-abc", "enabled": True},
        format="json",
    )
    assert response.status_code == 200
    body = response.json()
    assert "api_key" not in body and body["has_api_key"] is True and body["enabled"] is True


def test_config_view_rejects_enable_without_key(client_a):
    response = client_a.patch(
        "/api/ai/llm-config/", {"provider": "openai", "enabled": True}, format="json"
    )
    assert response.status_code == 400


def test_config_view_rejects_not_yet_supported(client_a):
    response = client_a.patch(
        "/api/ai/llm-config/",
        {"provider": "gemini", "api_key": "x", "enabled": True},
        format="json",
    )
    assert response.status_code == 400


def test_config_view_needs_owner(client):
    # `client` (no login) -> 401; kept minimal, the role gate itself is covered by RolePermission
    # tests elsewhere (test_profile_api.py and friends use the same _TenantSingletonView base).
    assert client.get("/api/ai/llm-config/").status_code == 401


def test_test_connection_ok(client_a, monkeypatch):
    monkeypatch.setattr(
        "apps.ai_engine.views.build_provider", lambda *a, **k: MockProvider(model="mock")
    )
    response = client_a.post(
        "/api/ai/llm-config/test/",
        {"provider": "openai", "api_key": "sk-x"},
        format="json",
    )
    assert response.status_code == 200 and response.json() == {
        "ok": True,
        "kind": "",
        "detail": "Kết nối thành công.",
    }


def test_test_connection_reports_error_kind(client_a, monkeypatch):
    def boom(*a, **k):
        raise LLMError("sai khóa", kind="auth")

    monkeypatch.setattr("apps.ai_engine.views.build_provider", boom)
    response = client_a.post(
        "/api/ai/llm-config/test/",
        {"provider": "openai", "api_key": "sk-wrong"},
        format="json",
    )
    assert response.status_code == 200
    assert response.json()["ok"] is False and response.json()["kind"] == "auth"


def test_test_connection_does_not_save_anything(client_a, monkeypatch):
    monkeypatch.setattr(
        "apps.ai_engine.views.build_provider", lambda *a, **k: MockProvider(model="mock")
    )
    client_a.post(
        "/api/ai/llm-config/test/", {"provider": "openai", "api_key": "sk-x"}, format="json"
    )
    config = TenantLLMConfig.objects.first()
    # "Kiểm tra kết nối" chỉ ghi lại kết quả thử ở đúng cấu hình ĐÃ LƯU (provider trùng), nó
    # không lưu khóa/nhà cung cấp gõ thử vào DB — ở đây provider đã lưu vẫn là mặc định.
    assert config is None or config.provider != "openai" or config.api_key != "sk-x"


# --- pipeline._reply end-to-end: key_source đúng cho LLMUsage (Đợt C) ------------------------


def test_pipeline_reply_records_tenant_key_source_on_success(conversation, settings, monkeypatch):
    settings.LLM_PROVIDER = "mock"
    tenant = conversation.tenant
    TenantLLMConfig.objects.create(
        tenant=tenant, provider=TenantLLMConfig.Provider.OPENAI, enabled=True, api_key="sk-x"
    )
    provider = _provider_with(lambda kwargs: _Response("Dạ vâng ạ."))
    import apps.ai_engine.llm as llm_module
    from apps.ai_engine import pipeline, routing
    from apps.ai_engine.models import LLMUsage

    monkeypatch.setattr(llm_module, "build_tenant_provider", lambda config: provider)
    prompt = type("P", (), {"messages": [LLMMessage("user", "chào")], "stable": ""})()
    pipeline._reply(conversation, prompt, "", "reply", routing.main_route("default"))
    row = LLMUsage.objects.filter(tenant=tenant, purpose="reply").latest("id")
    assert row.key_source == "tenant"


def test_pipeline_reply_falls_back_to_platform_key_source_on_call_time_error(
    conversation, settings, monkeypatch
):
    """Khóa khách lỗi lúc gọi thật -> AI vẫn trả lời bằng khóa chung, lượt đó ghi
    key_source="platform" (tính vào trần của khách, quyết định anh Sơn #3)."""
    settings.LLM_PROVIDER = "mock"
    tenant = conversation.tenant
    TenantLLMConfig.objects.create(
        tenant=tenant, provider=TenantLLMConfig.Provider.OPENAI, enabled=True, api_key="sk-bad"
    )

    def _broken(kwargs):
        raise openai.AuthenticationError(
            "invalid key", response=httpx.Response(401, request=REQUEST), body=None
        )

    provider = _provider_with(_broken)
    import apps.ai_engine.llm as llm_module
    from apps.ai_engine import pipeline, routing
    from apps.ai_engine.models import LLMUsage

    monkeypatch.setattr(llm_module, "build_tenant_provider", lambda config: provider)
    prompt = type("P", (), {"messages": [LLMMessage("user", "chào")], "stable": ""})()
    result = pipeline._reply(conversation, prompt, "", "reply", routing.main_route("default"))
    assert result.provider == "mock"  # trả lời được bằng khóa chung, không vỡ cả lượt
    row = LLMUsage.objects.filter(tenant=tenant, purpose="reply").latest("id")
    assert row.key_source == "platform"


# --- Model của khóa riêng: không gửi tên model Claude của nền tảng cho khóa khách --------------


def _capture_openai(monkeypatch) -> list[dict]:
    """Fake the SDK client only, so the real ``build_tenant_provider`` runs."""
    seen: list[dict] = []

    def handler(kwargs):
        seen.append(kwargs)
        return _Response('{"reply": "Da vang a."}')

    monkeypatch.setattr(openai, "OpenAI", lambda **kwargs: _FakeClient(handler))
    return seen


@pytest.mark.parametrize(
    "provider,model_name,base_url,expected",
    [
        ("openai", "", "", "gpt-5.1"),
        ("openai", "gpt-5-mini", "", "gpt-5-mini"),
        ("openai_compatible", "qwen-3", "https://llm.example.com/v1", "qwen-3"),
    ],
)
def test_tenant_openai_key_is_asked_for_its_own_model(
    conversation, settings, monkeypatch, provider, model_name, base_url, expected
):
    """Lỗi 31/12/2026: tên model Claude của nền tảng bị gửi sang khóa OpenAI của khách."""
    from apps.ai_engine import pipeline, routing
    from apps.ai_engine.models import LLMUsage

    settings.LLM_PROVIDER = "mock"
    tenant = conversation.tenant
    TenantLLMConfig.objects.create(
        tenant=tenant,
        provider=provider,
        enabled=True,
        api_key="sk-x",
        model_name=model_name,
        base_url=base_url,
    )
    seen = _capture_openai(monkeypatch)
    prompt = type("P", (), {"messages": [LLMMessage("user", "chao")], "stable": ""})()

    for route in (routing.main_route("default"), routing.fast_route()):
        pipeline._reply(conversation, prompt, "", "reply", route)
    # A caller outside the reply path that names a platform model (style.polish does).
    get_llm_provider("main", tenant=tenant).generate(
        [LLMMessage("user", "chao")], model=settings.LLM_MODEL_FAST
    )

    assert [call["model"] for call in seen] == [expected] * 3
    assert LLMUsage.objects.filter(tenant=tenant, key_source="tenant").count() == 2


class _FakeMessages:
    def __init__(self, seen):
        self._seen = seen

    def create(self, **kwargs):
        self._seen.append(kwargs)
        usage = type("U", (), {"input_tokens": 1, "output_tokens": 1})()
        return type(
            "R",
            (),
            {"content": [], "usage": usage, "model": kwargs["model"], "stop_reason": "end_turn"},
        )()


@pytest.mark.parametrize(
    "model_name,expected,keeps_hints",
    [("", "claude-haiku-5-5", True), ("claude-opus-4-8", "claude-opus-4-8", False)],
)
def test_tenant_anthropic_key_model_choice(
    tenant_a, monkeypatch, model_name, expected, keeps_hints
):
    """Để trống model: theo phân luồng của nền tảng. Có ghi model: dùng đúng model đó."""
    import anthropic

    seen: list[dict] = []
    client = type("C", (), {})()
    client.messages = _FakeMessages(seen)
    client.beta = type("B", (), {"messages": _FakeMessages(seen)})()
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kwargs: client)
    TenantLLMConfig.objects.create(
        tenant=tenant_a,
        provider=TenantLLMConfig.Provider.ANTHROPIC,
        enabled=True,
        api_key="sk-ant-x",
        model_name=model_name,
    )

    get_llm_provider("main", tenant=tenant_a).generate(
        [LLMMessage("user", "chao")], model="claude-haiku-5-5", effort="low", thinking="disabled"
    )

    assert seen[0]["model"] == expected
    assert ("thinking" in seen[0]) is keeps_hints
    assert ("output_config" in seen[0]) is keeps_hints


def test_fallback_is_logged_without_the_key(tenant_a, settings, monkeypatch, caplog):
    from apps.ai_engine.llm import generate_with_fallback

    settings.LLM_PROVIDER = "mock"
    TenantLLMConfig.objects.create(
        tenant=tenant_a, provider="openai", enabled=True, api_key="sk-secret-value"
    )

    def handler(kwargs):
        raise _status_error(404, "model not found for sk-secret-value")

    monkeypatch.setattr(openai, "OpenAI", lambda **kwargs: _FakeClient(handler))

    _, key_source = generate_with_fallback("main", tenant_a, [LLMMessage("user", "chao")])

    assert key_source == "platform"
    assert "(model)" in caplog.text
    assert "sk-secret-value" not in caplog.text


def test_test_connection_sends_the_reply_schema(client_a, monkeypatch):
    from apps.ai_engine.prompt import REPLY_SCHEMA

    seen = _capture_openai(monkeypatch)
    response = client_a.post(
        "/api/ai/llm-config/test/", {"provider": "openai", "api_key": "sk-x"}, format="json"
    )

    assert response.json()["ok"] is True
    assert seen[0]["response_format"]["json_schema"]["schema"] == REPLY_SCHEMA
