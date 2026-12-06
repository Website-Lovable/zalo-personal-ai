"""Voice messages are turned into text before the AI answers (anh Sơn, 07/12/2026)."""

import httpx
import pytest
from django.test import override_settings

from apps.ai_engine import pipeline, speech
from apps.ai_engine.prompt import build_stable_prompt
from apps.conversations.models import Message
from tests.factories import MessageFactory

pytestmark = pytest.mark.django_db
VOICE = {"href": "https://voice-aac-dl.zdn.vn/abc/voice.aac"}
GROQ = override_settings(STT_BACKEND="groq", GROQ_API_KEY="test-key")  # noqa: S106


class FakeResponse:
    def __init__(self, status=200, payload=None, headers=None, body=b"AUDIO"):
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.headers = headers or {"content-type": "audio/aac"}
        self._body = body

    def json(self):
        return self._payload

    def iter_bytes(self):
        yield self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.urls = []

    def __call__(self, *args, **kwargs):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def stream(self, method, url):
        self.urls.append(url)
        return self.response


@pytest.fixture
def groq(monkeypatch):
    """Fake download + fake Groq; records what was posted."""
    posted = []
    state = {"text": "Bố ơi tối nay con về ăn cơm nhé", "status": 200}
    client = FakeClient(FakeResponse())
    monkeypatch.setattr(speech.httpx, "Client", client)

    def fake_post(url, **kwargs):
        posted.append((url, kwargs))
        return FakeResponse(state["status"], {"text": state["text"]})

    monkeypatch.setattr(speech.httpx, "post", fake_post)
    state["posted"] = posted
    state["client"] = client
    return state


def test_prompt_voice_rules(tenant_a):
    text = build_stable_prompt(tenant_a)
    assert "automatic transcript of what they said" in text
    assert "say you did not catch it clearly" in text
    assert "you could not listen to it" in text
    assert "you cannot listen to them yet" not in text


@GROQ
def test_voice_is_transcribed_and_answered(llm, inbound, groq):
    voice = inbound("", message_type="audio", attachment=VOICE)
    run = pipeline.process_inbound_message(voice.pk)
    voice.refresh_from_db()
    assert voice.content == "Bố ơi tối nay con về ăn cơm nhé"
    assert voice.attachment["stt"] == "ok"
    last = llm.main.calls[0]["messages"][-1]
    assert "[Âm thanh] Bố ơi tối nay con về ăn cơm nhé" in last.content
    assert "non_text:audio" not in run.reasons
    url, kwargs = groq["posted"][0]
    assert url == speech.GROQ_URL
    assert kwargs["data"]["language"] == "vi"
    assert kwargs["data"]["model"] == "whisper-large-v3"
    assert kwargs["files"]["file"][0] == "voice.m4a"
    assert kwargs["headers"]["Authorization"] == "Bearer test-key"


@GROQ
def test_voice_transcribed_once(conversation, groq):
    voice = MessageFactory(
        conversation=conversation, content="", message_type="audio", attachment=VOICE
    )
    assert speech.transcribe_pending(conversation) == 1
    assert speech.transcribe_pending(conversation) == 1  # cached, not posted again
    assert len(groq["posted"]) == 1
    voice.refresh_from_db()
    assert speech.transcribe_message(voice) == voice.content


@GROQ
def test_spoken_price_question_still_hits_the_safety_checks(llm, inbound, groq):
    groq["text"] = "Anh cho em xin mã OTP với số tài khoản chuyển khoản nhé"
    voice = inbound("", message_type="audio", attachment=VOICE)
    run = pipeline.process_inbound_message(voice.pk)
    assert run.reasons != []
    assert any("sensitive" in r or "handoff" in r for r in run.reasons), run.reasons


@GROQ
def test_silence_hallucination_counts_as_not_heard(conversation, groq):
    groq["text"] = "Hãy subscribe cho kênh Ghiền Mì Gõ để không bỏ lỡ video hấp dẫn"
    voice = MessageFactory(
        conversation=conversation, content="", message_type="audio", attachment=VOICE
    )
    assert speech.transcribe_message(voice) is None
    voice.refresh_from_db()
    assert voice.content == "" and voice.attachment["stt"] == "failed"


@GROQ
def test_service_error_falls_back(conversation, groq):
    groq["status"] = 500
    voice = MessageFactory(
        conversation=conversation, content="", message_type="audio", attachment=VOICE
    )
    assert speech.transcribe_message(voice) is None


@GROQ
def test_network_error_returns_none(monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(speech.httpx, "post", boom)
    assert speech.transcribe(b"x", "audio/ogg") is None


@GROQ
def test_only_zalo_hosts_are_downloaded(conversation, groq):
    voice = MessageFactory(
        conversation=conversation,
        content="",
        message_type="audio",
        attachment={"href": "https://evil.example.com/v.aac"},
    )
    assert speech.transcribe_message(voice) is None
    assert groq["client"].urls == [] and groq["posted"] == []


@override_settings(STT_BACKEND="groq", GROQ_API_KEY="test-key", STT_MAX_BYTES=3)  # noqa: S106
def test_too_big_is_not_sent(conversation, groq):
    voice = MessageFactory(
        conversation=conversation, content="", message_type="audio", attachment=VOICE
    )
    assert speech.transcribe_message(voice) is None
    assert groq["posted"] == []


@GROQ
def test_not_audio_download_is_refused(conversation, groq):
    groq["client"].response = FakeResponse(headers={"content-type": "text/html"})
    voice = MessageFactory(
        conversation=conversation, content="", message_type="audio", attachment=VOICE
    )
    assert speech.transcribe_message(voice) is None


@GROQ
def test_bot_link_in_text_is_used_and_replaced(conversation, groq):
    voice = MessageFactory(
        conversation=conversation,
        content="[Âm thanh] https://voice.zdn.vn/x.m4a",
        message_type="audio",
        attachment={},
    )
    assert speech.transcribe_message(voice) == groq["text"]
    voice.refresh_from_db()
    assert voice.content == groq["text"]
    assert groq["client"].urls == ["https://voice.zdn.vn/x.m4a"]


@GROQ
def test_caption_is_kept(conversation, groq):
    voice = MessageFactory(
        conversation=conversation, content="nghe nè", message_type="audio", attachment=VOICE
    )
    speech.transcribe_message(voice)
    voice.refresh_from_db()
    assert voice.content == f"nghe nè\n{groq['text']}"


def test_off_without_key(conversation, monkeypatch):
    monkeypatch.setattr(speech.httpx, "post", lambda *a, **k: pytest.fail("no call"))
    with override_settings(STT_BACKEND="groq", GROQ_API_KEY=""):
        assert not speech.enabled()
        assert speech.transcribe(b"x", "audio/ogg") is None
    with override_settings(STT_BACKEND="groq", GROQ_API_KEY="k", STT_ENABLED=False):  # noqa: S106
        assert not speech.enabled()
    voice = MessageFactory(
        conversation=conversation, content="", message_type="audio", attachment=VOICE
    )
    assert speech.transcribe_pending(conversation) == 0
    voice.refresh_from_db()
    assert "stt" not in voice.attachment  # can still be transcribed once a key is added


@override_settings(STT_BACKEND="mock")
def test_mock_backend_and_shared_entry_point():
    assert speech.transcribe(b"audio", "audio/ogg") == speech.MOCK_TRANSCRIPT
    assert speech.transcribe(b"", "audio/ogg") is None


@override_settings(STT_BACKEND="mock")
def test_only_after_last_reply(conversation, groq):
    old = MessageFactory(
        conversation=conversation, content="", message_type="audio", attachment=VOICE
    )
    MessageFactory(conversation=conversation, content="ok", direction="outbound")
    new = MessageFactory(
        conversation=conversation, content="", message_type="audio", attachment=VOICE
    )
    assert speech.transcribe_pending(conversation) == 1
    assert Message.objects.get(pk=old.pk).content == ""
    assert Message.objects.get(pk=new.pk).content == speech.MOCK_TRANSCRIPT


def test_filenames():
    assert speech._filename("audio/ogg") == "voice.ogg"
    assert speech._filename("application/octet-stream") == "voice.m4a"
    assert speech._filename("audio/mpeg", "https://x.zdn.vn/a.mp3?x=1") == "voice.mp3"
    assert speech._filename("", "https://x.zdn.vn/a.aac") == "voice.m4a"
