"""Picture services, card layout, forbidden content and tenant-scoped daily limits."""

import base64
import io
import json

import httpx
import pytest
from django.test import override_settings
from PIL import Image

from apps.design import services
from apps.design.compose import SIZES, compose
from apps.design.generator import (
    CloudflareGenerator,
    GeneratorError,
    TemplateGenerator,
    get_generator,
)
from apps.design.models import DesignImage
from apps.design.rules import IMAGE_RULE, SCENE_SUFFIX, blocked_reason
from tests.factories import ContactFactory, ConversationFactory

pytestmark = pytest.mark.django_db


def _jpeg_b64(size=(64, 64)) -> str:
    out = io.BytesIO()
    Image.new("RGB", size, (200, 100, 50)).save(out, "JPEG")
    return base64.b64encode(out.getvalue()).decode()


def _cloudflare(handler, model="@cf/black-forest-labs/flux-1-schnell"):
    return CloudflareGenerator("acc", "tok", model, transport=httpx.MockTransport(handler))


def test_cloudflare_flux1_json_request():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"success": True, "result": {"image": _jpeg_b64()}})

    picture = _cloudflare(handler).generate("pink peonies", 1080, 1350)
    assert picture.provider == "cloudflare" and picture.image.size == (64, 64)
    assert seen["url"].endswith("/accounts/acc/ai/run/@cf/black-forest-labs/flux-1-schnell")
    assert seen["auth"] == "Bearer tok"
    assert seen["body"]["prompt"] == "pink peonies" + SCENE_SUFFIX


def test_cloudflare_flux2_multipart_request():
    seen = {}

    def handler(request):
        seen["type"] = request.headers["content-type"]
        seen["body"] = request.content
        return httpx.Response(200, json={"result": {"image": _jpeg_b64()}})

    _cloudflare(handler, "@cf/black-forest-labs/flux-2-klein-4b").generate("sea", 1280, 720)
    assert seen["type"].startswith("multipart/form-data")
    assert b'name="width"' in seen["body"] and b"1280" in seen["body"]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, json={"success": False, "errors": [{"message": "auth"}]}),
        httpx.Response(200, json={"result": {}}),
        httpx.Response(502, text="bad gateway"),
        httpx.Response(200, json={"result": {"image": base64.b64encode(b"junk").decode()}}),
    ],
)
def test_cloudflare_errors(response):
    with pytest.raises(GeneratorError):
        _cloudflare(lambda request: response).generate("x", 10, 10)


def test_cloudflare_network_error():
    def handler(request):
        raise httpx.ConnectError("down")

    with pytest.raises(GeneratorError):
        _cloudflare(handler).generate("x", 10, 10)


def test_generator_choice():
    assert isinstance(get_generator(), TemplateGenerator)
    with override_settings(CLOUDFLARE_ACCOUNT_ID="a", CLOUDFLARE_AI_API_TOKEN="t"):
        assert isinstance(get_generator(), CloudflareGenerator)


@pytest.mark.parametrize("kind", list(SIZES))
def test_compose_every_kind(kind):
    picture = TemplateGenerator().generate("tet red apricot", 400, 400).image
    jpeg = compose(picture, kind, "Chúc Mừng Năm Mới", "An khang thịnh vượng\nVạn sự như ý")
    assert Image.open(io.BytesIO(jpeg)).size == SIZES[kind]


def test_compose_plain_illustration_and_long_poem():
    picture = TemplateGenerator().generate("", 300, 300).image
    plain = compose(picture, "illustration", "", "")
    assert Image.open(io.BytesIO(plain)).size == SIZES["illustration"]
    poem = "\n".join(["Trăng lên đầu ngõ sáng ngời, gió đưa hương lúa khắp nơi"] * 30)
    assert compose(picture, "poem", "Trăng quê", poem)[:2] == b"\xff\xd8"


@pytest.mark.parametrize(
    "text,blocked",
    [
        ("pink peonies, watercolor", ""),
        ("Chúc mừng sinh nhật, sung sướng cả ngày", ""),
        ("realistic portrait of my boss", "portrait"),
        ("Ảnh CHÂN DUNG ca sĩ", "chan dung"),
        ("ảnh căn cước của tôi", "can cuoc"),
        ("a gun on the table", "gun"),
        ("sexy girl", "sexy"),
    ],
)
def test_blocked_words(text, blocked):
    assert blocked_reason(text) == blocked


def test_rule_mentions_the_forbidden_subjects():
    assert "You never draw or invent a person yourself" in IMAGE_RULE
    assert "Never say you cannot put their photo in a" in IMAGE_RULE


def test_render_falls_back_to_template_when_the_service_fails(monkeypatch, tenant_a):
    class Broken:
        def generate(self, *args):
            raise GeneratorError("cloudflare HTTP 500")

    monkeypatch.setattr(services, "get_generator", lambda: Broken())
    conversation = ConversationFactory(contact=ContactFactory(tenant=tenant_a))
    design = DesignImage.objects.create(
        tenant=tenant_a, conversation=conversation, kind="card", title="Cảm ơn"
    )
    jpeg, provider, _, width, height = services.render(design)
    assert provider == "template" and (width, height) == SIZES["card"]
    assert design.error.startswith("cloudflare HTTP 500")


@override_settings(AI_IMAGE_DAILY_LIMIT_PER_TENANT=2, AI_IMAGE_DAILY_LIMIT_PER_CONTACT=5)
def test_daily_limit_is_per_tenant(tenant_a, tenant_b):
    conv_a = ConversationFactory(contact=ContactFactory(tenant=tenant_a))
    conv_b = ConversationFactory(contact=ContactFactory(tenant=tenant_b))
    for status in ("sent", "pending", "failed", "blocked"):
        DesignImage.objects.create(tenant=tenant_b, conversation=conv_b, kind="card", status=status)
    assert services.remaining_today(conv_a) == 2  # tenant B's images never count for A
    assert services.remaining_today(conv_b) == 0  # failed/blocked do not count, 2 others do
