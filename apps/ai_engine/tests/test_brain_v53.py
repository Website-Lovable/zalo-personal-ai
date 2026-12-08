"""Bộ não V5.3 (anh Sơn 07/12/2026): expert work on every request, and the contact's own photo
(also sent as a .jpg file) put into the poster instead of "con không ghép ảnh được"."""

import base64
import importlib
import io

import pytest
from django.test import override_settings
from PIL import Image

from apps.ai_engine import brain, media, pipeline
from apps.ai_engine.llm import LLMImage
from apps.ai_engine.models import AIReplyLog
from apps.ai_engine.prompt import (
    REPLY_SCHEMA,
    attach_images,
    build_messages,
    build_stable_prompt,
    photo_burst,
)
from apps.channels.models import Channel
from apps.conversations.models import Message
from apps.design import services
from apps.design.compose import SIZES, compose, photo_box
from apps.design.generator import TemplateGenerator
from apps.design.models import DesignImage
from apps.design.rules import blocked_reason
from tests.factories import MessageFactory

FakePersonalAdapter = importlib.import_module(
    "apps.channels.providers.personal_unofficial.fake"
).FakePersonalAdapter
pytestmark = pytest.mark.django_db

FILE_PHOTO = {
    "href": "https://f21-zfcloud.zdn.vn/abc/34366868_1063529_711079051264_n.jpg",
    "title": "34366868_1063529_711079051264_n.jpg",
}
POEM = [
    "Bố là bóng mát con nương",
    "Con là nắng ấm trên đường bố đi",
    "Dù cho gió bão ngại gì",
    "Tay con nắm bố, mọi khi ấm lòng",
]
POSTER = {
    "kind": "poem",
    "scene": "fresh pink roses and soft morning light",
    "title": "Tình cha con - Tặng Bố",
    "text": "\n".join(POEM),
    "use_photo": True,
}
BLUE = (20, 60, 220)


def _photo(colour=BLUE, size=(600, 400)) -> LLMImage:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "JPEG")
    return LLMImage("image/jpeg", base64.b64encode(out.getvalue()).decode())


@pytest.fixture(autouse=True)
def _fake():
    FakePersonalAdapter.reset()
    yield
    FakePersonalAdapter.reset()


@pytest.fixture
def personal(monkeypatch):
    monkeypatch.setattr(Channel, "is_personal", property(lambda self: True))
    monkeypatch.setattr(pipeline, "_personal_human_delay", lambda text, **kw: 0)


# --- photos sent as files --------------------------------------------------------------------


def test_jpg_file_is_a_photo(conversation):
    jpg = MessageFactory(conversation=conversation, message_type="file", attachment=FILE_PHOTO)
    pdf = MessageFactory(
        conversation=conversation,
        message_type="file",
        attachment={"href": "https://f21-zfcloud.zdn.vn/a/hop-dong.pdf", "title": "hop-dong.pdf"},
    )
    image = MessageFactory(conversation=conversation, message_type="image")
    assert media.is_photo(jpg) and media.is_photo(image)
    assert not media.is_photo(pdf)
    assert media.photo_links(jpg) == [FILE_PHOTO["href"]]
    turns = build_messages([jpg])
    assert turns[0].content.startswith("[Ảnh (gửi dạng tệp)]")


def test_jpg_file_with_design_request_is_shown_to_the_model(conversation, monkeypatch):
    monkeypatch.setattr(media, "fetch_image", lambda url: _photo())
    jpg = MessageFactory(conversation=conversation, message_type="file", attachment=FILE_PHOTO)
    ask = MessageFactory(
        conversation=conversation,
        content="thiết kế cho bố cái poster 2 bố con mình kèm bài thơ lục bát nhé",
    )
    recent = [jpg, ask]
    out = attach_images(build_messages(recent), recent)
    assert len(out[-1].images) == 1
    assert "photo(s) the contact sent are attached" in out[-1].content


def test_design_request_later_shows_the_earlier_photo_again(conversation, monkeypatch):
    monkeypatch.setattr(media, "fetch_image", lambda url: _photo())
    jpg = MessageFactory(conversation=conversation, message_type="file", attachment=FILE_PHOTO)
    reply = MessageFactory(conversation=conversation, direction="outbound", content="Dạ con nhận")
    ask = MessageFactory(
        conversation=conversation, content="sao trong ảnh không có hình 2 bố con mình vậy"
    )
    recent = [jpg, reply, ask]
    assert photo_burst(recent) == [jpg]
    out = attach_images(build_messages(recent), recent)
    assert len(out[-1].images) == 1 and "sent earlier and now asks about" in out[-1].content


def test_asks_design():
    assert media.asks_design("Làm cho bố cái poster nhé")
    assert media.asks_design("ghép ảnh hai mẹ con vào thiệp")
    assert not media.asks_design("Bố ăn cơm chưa")


# --- the photo goes into the poster ----------------------------------------------------------


def test_compose_places_the_photo_whole_in_its_frame():
    width, height = SIZES["poem"]
    background = TemplateGenerator().generate("pink roses", width, height).image
    jpeg = compose(
        background,
        "poem",
        "Tình cha con",
        "\n".join(POEM),
        photos=[Image.new("RGB", (600, 400), BLUE)],
    )
    out = Image.open(io.BytesIO(jpeg)).convert("RGB")
    left, top, right, bottom = photo_box("poem", width, height)
    centre = out.getpixel(((left + right) // 2, (top + bottom) // 2))
    assert all(abs(a - b) < 30 for a, b in zip(centre, BLUE, strict=True))


@pytest.mark.parametrize("kind", ["card", "banner", "illustration"])
@pytest.mark.parametrize("count", [1, 2, 3, 4])
def test_compose_with_several_photos_every_kind(kind, count):
    width, height = SIZES[kind]
    background = TemplateGenerator().generate("roses", width, height).image
    photos = [Image.new("RGB", (300 + 50 * i, 500), BLUE) for i in range(count)]
    jpeg = compose(background, kind, "Gia đình", "Thương cả nhà", photos=photos)
    assert Image.open(io.BytesIO(jpeg)).size == (width, height)


def test_people_words_allowed_only_around_the_contacts_own_photo():
    assert blocked_reason("Chân dung hai bố con") == "chan dung"
    assert blocked_reason("Chân dung hai bố con", allow_people=True) == ""
    assert blocked_reason("ảnh khoả thân", allow_people=True) == "khoa than"


def _poster_run(llm, inbound, capture, image=POSTER):
    llm.reply(
        "Con ghép ảnh hai bố con vào poster kèm bài thơ, bố đợi con chút nha ❤️",
        image=image,
        poem={"form": "luc_bat", "lines": POEM},
    )
    inbound("", message_type="file", attachment=FILE_PHOTO)
    with capture(execute=True):
        return pipeline.process_inbound_message(
            inbound("hay quá, thiết kế cho bố cái poster 2 bố con mình kèm bài thơ lục bát nhé").pk
        )


def test_poster_with_the_contacts_photo_is_sent(
    llm, inbound, personal, monkeypatch, django_capture_on_commit_callbacks
):
    monkeypatch.setattr(media, "fetch_image", lambda url: _photo())
    run = _poster_run(llm, inbound, django_capture_on_commit_callbacks)
    assert run.outcome == AIReplyLog.Outcome.SENT
    assert "design_with_photo" in run.reasons
    design = DesignImage.objects.get()
    assert design.status == "sent" and design.photo_urls == [[FILE_PHOTO["href"]]]
    assert design.text == "\n".join(POEM)
    _, _, jpeg, width, height = FakePersonalAdapter.images[0]
    out = Image.open(io.BytesIO(jpeg)).convert("RGB")
    left, top, right, bottom = photo_box("poem", width, height)
    centre = out.getpixel(((left + right) // 2, (top + bottom) // 2))
    assert all(abs(a - b) < 30 for a, b in zip(centre, BLUE, strict=True))
    assert Message.objects.filter(message_type="image", direction="outbound").exists()


def test_poster_still_sent_when_the_photo_cannot_be_loaded(
    llm, inbound, personal, monkeypatch, django_capture_on_commit_callbacks
):
    monkeypatch.setattr(media, "fetch_image", lambda url: None)
    _poster_run(llm, inbound, django_capture_on_commit_callbacks)
    design = DesignImage.objects.get()
    assert design.status == "sent" and "photo_unavailable" in design.error


def test_no_photo_when_the_model_does_not_ask(
    llm, inbound, personal, monkeypatch, django_capture_on_commit_callbacks
):
    monkeypatch.setattr(media, "fetch_image", lambda url: _photo())
    no_photo = {**POSTER, "use_photo": False}
    _poster_run(llm, inbound, django_capture_on_commit_callbacks, image=no_photo)
    assert DesignImage.objects.get().photo_urls == []


@override_settings(AI_IMAGE_MAX_PHOTOS=1)
def test_use_photo_without_any_photo_is_noted(
    llm, inbound, personal, django_capture_on_commit_callbacks
):
    llm.reply("Con làm poster tặng bố nè", image=POSTER)
    with django_capture_on_commit_callbacks(execute=True):
        run = pipeline.process_inbound_message(inbound("Làm poster tặng bố nhé").pk)
    assert "design_photo_missing" in run.reasons
    assert DesignImage.objects.get().photo_urls == []


def test_record_request_keeps_at_most_four_photos(conversation, monkeypatch):
    monkeypatch.setattr(Channel, "is_personal", property(lambda self: True))
    request = {**services.parse_request('{"image": {"kind": "card", "use_photo": true}}')}
    assert request["use_photo"] is True
    request["photo_urls"] = [["https://a.zdn.vn/1.jpg", "https://a.zdn.vn/t1.jpg"]] * 6
    design = services.record_request(None, conversation, request)
    assert len(design.photo_urls) == 4 and design.status == "pending"


# --- the brain -------------------------------------------------------------------------------


def test_brain_is_v53_with_expert_rules(tenant_a):
    assert brain.BRAIN_VERSION in ("V5.3", "V5.4")
    prompt = build_stable_prompt(tenant_a)
    assert f"bộ não Zalo AI {brain.BRAIN_VERSION}" in prompt
    assert "Bổ sung V5.3. Expert work on every request" in prompt
    assert "work as the best expert in the world in that field" in prompt
    assert "BHK method" in prompt and "score close to 100/100" in prompt
    assert "against morals and family values" in prompt
    assert "The contact's own photo in the design (use_photo)" in prompt
    assert "A photo sent as a file" in prompt


def test_schema_has_use_photo():
    image = REPLY_SCHEMA["properties"]["image"]
    assert image["properties"]["use_photo"] == {"type": "boolean"}
    assert "use_photo" in image["required"]


# --- poster look v2 (anh Sơn 07/12: "nền đơn điệu, đóng khung nhìn cứng") ---------------


def test_photo_has_soft_brush_edges_not_a_frame():
    from apps.design.art import brush_mask

    mask = brush_mask((800, 600), 27, seed=1)
    w, h = mask.size
    middle = mask.crop((int(w * 0.075), int(h * 0.075), int(w * 0.925), int(h * 0.925)))
    assert min(middle.getextrema()) >= 200  # the photo itself stays visible
    assert mask.getpixel((2, 2)) == 0 and mask.getpixel((w - 3, h // 2)) < 128  # soft edge


def test_painted_background_is_layered_and_themed():
    from apps.design.art import background, theme_for

    assert theme_for("tet apricot blossoms").name == "tet"
    assert theme_for("warm family, father").name == "warm"
    assert theme_for("anything").name == "rose"
    image = background("pink roses", 480, 270, seed=1)
    colours = image.resize((48, 27)).getcolors(48 * 27)
    assert len(colours) > 200  # washes and grain, not a flat two-colour gradient


def test_bundled_fonts_have_every_vietnamese_letter():
    from django.conf import settings
    from PIL import ImageFont

    letters = "ẮẰẲẴẶắằẳẵặẤẦẨẪẬấầẩẫậĐđẾỀỂỄỆếềểễệỐỒỔỖỘốồổỗộỚỜỞỠỢớờởỡợỨỪỬỮỰứừửữựỲỴỶỸỳỵỷỹ"
    for path in (settings.AI_IMAGE_FONT_TITLE, settings.AI_IMAGE_FONT_POEM):
        font = ImageFont.truetype(path, 40)
        notdef = font.getmask("￿").getbbox()
        assert all(font.getmask(c).getbbox() != notdef for c in letters), path


def test_painted_poster_with_photo_keeps_text_readable():
    from apps.design.compose import _layout, text_box

    width, height = SIZES["poem"]
    scene = "fresh pink roses, warm family"
    background = TemplateGenerator().generate(scene, width, height).image
    poem = "\n".join(POEM)
    jpeg = compose(
        background,
        "poem",
        "Tình cha con",
        poem,
        photos=[_photo_image()],
        scene=scene,
        painted=True,
        seed=3,
    )
    assert len(jpeg) < 1_000_000
    out = Image.open(io.BytesIO(jpeg)).convert("L")
    layout = _layout("poem", "Tình cha con", poem, text_box("poem", width, height, True), width)
    left, top, right, bottom = (int(v) for v in layout["area"])
    light = sorted(p for p in out.crop((left, top, right, bottom)).tobytes() if p > 150)
    assert light[len(light) // 20] > 200  # the mist keeps the paper behind the poem light


def _photo_image():
    return Image.new("RGB", (600, 400), BLUE)
