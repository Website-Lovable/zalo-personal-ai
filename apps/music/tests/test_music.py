"""Songwriting: the rule in the prompt, the recording request, limits, sending the mp3."""

import importlib
import json

import httpx
import pytest
from django.test import override_settings

from apps.ai_engine import pipeline
from apps.ai_engine.models import AIControl, AIReplyLog
from apps.ai_engine.prompt import REPLY_SCHEMA, build_stable_prompt, build_volatile_prompt
from apps.channels.models import Channel
from apps.conversations.models import Message
from apps.memory.services import get_context
from apps.music import generator, services
from apps.music.models import Song
from apps.music.rules import AVAILABLE, UNAVAILABLE, blocked_reason
from tests.factories import ChannelFactory, ContactFactory, ConversationFactory

FakePersonalAdapter = importlib.import_module(
    "apps.channels.providers.personal_unofficial.fake"
).FakePersonalAdapter
pytestmark = pytest.mark.django_db
Outcome = AIReplyLog.Outcome

LYRICS = "Mừng sinh nhật mẹ\n\n[C]Mẹ ơi con [Am]nhớ dáng mẹ [F]hiền..."
SONG = {
    "make_audio": True,
    "title": "Mừng sinh nhật mẹ",
    "style": "gentle Vietnamese acoustic ballad, warm female vocal, piano, 72 bpm",
    "sections": [
        {"name": "Verse 1", "lines": ["[C]Mẹ ơi con [Am]nhớ dáng mẹ [F]hiền", "Tóc mẹ pha sương"]},
        {"name": "Chorus", "lines": ["Mừng sinh nhật mẹ yêu", "Con thương mẹ nhiều"]},
        {"name": "Empty", "lines": ["  "]},
    ],
}
MUSIC_ON = {"AI_MUSIC_BACKEND": "mock", "AI_MUSIC_ENABLED": True}


@pytest.fixture(autouse=True)
def _fake():
    FakePersonalAdapter.reset()
    yield
    FakePersonalAdapter.reset()


@pytest.fixture
def personal(monkeypatch):
    monkeypatch.setattr(Channel, "is_personal", property(lambda self: True))
    monkeypatch.setattr(pipeline, "_personal_human_delay", lambda text, **kw: 0)


def _send(llm, inbound, django_capture_on_commit_callbacks, song=SONG, text=LYRICS):
    llm.reply(text, song=song)
    msg = inbound("Con viết tặng mẹ một bài hát sinh nhật rồi hát cho mẹ nghe nha")
    with django_capture_on_commit_callbacks(execute=True):
        return pipeline.process_inbound_message(msg.pk)


# --- prompt -------------------------------------------------------------------------------


def test_rule_and_schema_are_in_the_prompt(tenant_a):
    for speak_as in ("owner", "assistant", "consultant"):
        AIControl.objects.update_or_create(tenant=tenant_a, defaults={"speak_as": speak_as})
        prompt = build_stable_prompt(tenant_a)
        assert "Songwriting (field 'song')" in prompt
        assert "Never copy the lyrics of an existing song" in prompt
        assert "never sắc/hỏi/ngã/nặng on a long held note" in prompt
        assert "lead, image, song, web_query" in prompt
    assert "song" in REPLY_SCHEMA["required"]
    assert REPLY_SCHEMA["properties"]["song"]["additionalProperties"] is False


def test_volatile_prompt_says_whether_a_recording_is_possible(conversation, personal):
    assert UNAVAILABLE in build_volatile_prompt(conversation, get_context(conversation))
    with override_settings(**MUSIC_ON):
        assert AVAILABLE in build_volatile_prompt(conversation, get_context(conversation))
        with override_settings(AI_MUSIC_DAILY_LIMIT_PER_CONTACT=0):
            assert services.availability_note(conversation) == UNAVAILABLE


def test_no_recording_off_personal_zalo(conversation):
    with override_settings(**MUSIC_ON):
        assert not services.enabled_for(conversation)


# --- parsing and checks --------------------------------------------------------------------


def test_parse_request_strips_chords_and_empty_sections():
    request = services.parse_request(json.dumps({"reply": "x", "song": SONG}))
    assert request["title"] == "Mừng sinh nhật mẹ"
    assert [s["name"] for s in request["sections"]] == ["Verse 1", "Chorus"]
    assert request["sections"][0]["lines"][0] == "Mẹ ơi con nhớ dáng mẹ hiền"


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        json.dumps({"reply": "x"}),
        json.dumps({"song": {**SONG, "make_audio": False}}),
        json.dumps({"song": {**SONG, "sections": []}}),
        json.dumps({"song": {**SONG, "sections": ["bad", {"name": "A", "lines": [""]}]}}),
    ],
)
def test_parse_request_without_a_recording(raw):
    assert services.parse_request(raw) == {}


def test_parse_request_names_unnamed_sections():
    raw = json.dumps({"song": {**SONG, "sections": [{"name": "", "lines": ["La la"]}]}})
    assert services.parse_request(raw)["sections"][0]["name"] == "Part 1"


@pytest.mark.parametrize(
    "style,lyrics,blocked",
    [
        ("ballad in the style of Sơn Tùng", "", "in the style"),
        ("acoustic, giọng ca sĩ Mỹ Tâm", "", "giong ca si"),
        ("pop cover", "", "cover"),
        ("ballad", "bài hát về chính trị", "chinh tri"),
        ("ballad", "Con muốn làm ca sĩ", ""),  # a lyric may say "ca sĩ"
        ("gentle ballad, piano", "Mẹ ơi con nhớ mẹ", ""),
    ],
)
def test_blocked_reason(style, lyrics, blocked):
    assert blocked_reason(style, "", lyrics) == blocked


# --- full flow -----------------------------------------------------------------------------


@override_settings(**MUSIC_ON)
def test_song_recorded_and_sent_after_the_lyrics(
    llm, inbound, personal, django_capture_on_commit_callbacks
):
    run = _send(llm, inbound, django_capture_on_commit_callbacks)
    assert run.outcome == Outcome.SENT and "song" in run.reasons
    text = run.output_message
    assert text.content.startswith("Mừng sinh nhật mẹ") and "[Am]" in text.content
    channel_id, thread_id, data, filename = FakePersonalAdapter.files[0]
    assert filename == "mung-sinh-nhat-me.mp3" and data.startswith(b"\xff\xfb")
    song = Song.objects.get()
    assert song.status == Song.Status.SENT and song.provider == "mock"
    assert bytes(song.audio) == data  # copy kept for the dashboard library
    assert song.tenant_id == run.tenant_id and song.reply_log_id == run.pk
    assert "Mẹ ơi con nhớ dáng mẹ hiền" in song.lyrics and "[C]" not in song.lyrics
    out = song.output_message
    assert out.message_type == Message.MessageType.AUDIO and out.is_ai_generated
    assert out.content == "[Bài hát AI sáng tác] Mừng sinh nhật mẹ"


def test_without_a_key_only_lyrics_are_sent(
    llm, inbound, personal, django_capture_on_commit_callbacks
):
    run = _send(llm, inbound, django_capture_on_commit_callbacks)
    assert run.outcome == Outcome.SENT and "song" not in run.reasons
    assert FakePersonalAdapter.files == [] and not Song.objects.exists()


@override_settings(**MUSIC_ON, AI_MUSIC_DAILY_LIMIT_PER_CONTACT=1)
def test_daily_limit_per_contact(llm, inbound, personal, django_capture_on_commit_callbacks):
    _send(llm, inbound, django_capture_on_commit_callbacks)
    run = _send(llm, inbound, django_capture_on_commit_callbacks)
    assert "song" not in run.reasons
    assert Song.objects.filter(status=Song.Status.OVER_LIMIT).count() == 1
    assert len(FakePersonalAdapter.files) == 1


@override_settings(**MUSIC_ON)
def test_blocked_style_is_never_recorded(
    llm, inbound, personal, django_capture_on_commit_callbacks
):
    song = {**SONG, "style": "ballad, voice of a famous singer"}
    _send(llm, inbound, django_capture_on_commit_callbacks, song=song)
    assert Song.objects.get().status == Song.Status.BLOCKED
    assert FakePersonalAdapter.files == []


@override_settings(**MUSIC_ON)
def test_draft_for_the_owner_gets_no_recording(llm, inbound, conversation, personal):
    conversation.contact.reply_permission = "draft_only"
    conversation.contact.save()
    llm.reply(LYRICS, song=SONG)
    run = pipeline.process_inbound_message(inbound("Hát cho mẹ nghe").pk)
    assert run.outcome != Outcome.SENT
    assert not Song.objects.exists()


def _pending(conversation, **kw):
    return Song.objects.create(
        tenant=conversation.tenant,
        conversation=conversation,
        title="Ru con",
        style="lullaby",
        sections=[{"name": "Verse", "lines": ["À ơi con ngủ"]}],
        seconds=30,
        **kw,
    )


@override_settings(**MUSIC_ON)
def test_emergency_stop_drops_a_pending_song(conversation, personal):
    song = _pending(conversation)
    AIControl.objects.update_or_create(
        tenant=conversation.tenant, defaults={"emergency_stop": True}
    )
    assert services.make_and_send(song.pk).status == Song.Status.DROPPED
    assert services.make_and_send(song.pk) is None  # no longer pending
    assert FakePersonalAdapter.files == []


@override_settings(**MUSIC_ON)
def test_service_error_and_send_failure(conversation, personal, monkeypatch):
    def broken(*args):
        raise generator.MusicError("http 422: bad_composition_plan")

    monkeypatch.setattr(generator.MockMusic, "record", broken)
    song = services.make_and_send(_pending(conversation).pk)
    assert song.status == Song.Status.FAILED and "bad_composition_plan" in song.error
    monkeypatch.undo()
    monkeypatch.setattr(Channel, "is_personal", property(lambda self: True))
    monkeypatch.setattr(FakePersonalAdapter, "send_file", lambda *a: "")
    assert services.make_and_send(_pending(conversation).pk).status == Song.Status.FAILED


@override_settings(**MUSIC_ON)
def test_restriction_while_sending_stops_the_channel(conversation, personal, monkeypatch):
    adapter = importlib.import_module("apps.channels.providers.personal_unofficial.adapter")
    stopped = []

    def restricted(*args):
        raise adapter.RestrictionDetected("blocked", "spam")

    monkeypatch.setattr(FakePersonalAdapter, "send_file", restricted)
    control = importlib.import_module("apps.channels.providers.personal_unofficial.control")
    monkeypatch.setattr(control, "handle_restriction", lambda ch, exc: stopped.append(exc.kind))
    song = services.make_and_send(_pending(conversation).pk)
    assert song.status == Song.Status.FAILED and stopped == ["blocked"]


def test_songs_stay_inside_their_tenant(tenant_a, tenant_b, personal):
    convs = []
    for tenant in (tenant_a, tenant_b):
        channel = ChannelFactory(tenant=tenant, status="active", mode="auto")
        contact = ContactFactory(channel=channel)
        convs.append(ConversationFactory(contact=contact))
    for _ in range(2):
        _pending(convs[0])
    with override_settings(**MUSIC_ON, AI_MUSIC_DAILY_LIMIT_PER_TENANT=2):
        assert services.remaining_today(convs[0]) == 0
        assert services.remaining_today(convs[1]) == 2
    assert Song.objects.for_tenant(tenant_b).count() == 0


# --- music service -------------------------------------------------------------------------


def test_composition_plan_shares_the_length():
    sections = [
        {"name": "Verse 1", "lines": ["a", "b", "c", "d"]},
        {"name": "Chorus", "lines": ["e"] * 4},
    ]
    plan = generator.composition_plan("ballad, piano", sections, 60)
    assert plan["positive_global_styles"] == ["ballad", "piano"]
    assert [s["duration_ms"] for s in plan["sections"]] == [30000, 30000]
    assert plan["sections"][1]["section_name"] == "Chorus"
    assert generator.composition_plan("", sections, 10)["positive_global_styles"]


def test_get_music_service(settings):
    settings.AI_MUSIC_BACKEND = "elevenlabs"
    settings.ELEVENLABS_API_KEY = ""
    assert generator.get_music_service() is None
    settings.ELEVENLABS_API_KEY = "k"
    assert isinstance(generator.get_music_service(), generator.ElevenLabsMusic)
    settings.AI_MUSIC_BACKEND = "off"
    assert generator.get_music_service() is None


def test_elevenlabs_request_and_errors(monkeypatch):
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return httpx.Response(200, content=b"ID3mp3")

    monkeypatch.setattr(generator.httpx, "post", post)
    service = generator.ElevenLabsMusic("key-1", "music_v1", 30)
    recording = service.record("ballad", [{"name": "Verse", "lines": ["À ơi"]}], 30)
    assert recording.audio == b"ID3mp3" and recording.provider == "elevenlabs"
    url, kwargs = calls[0]
    assert url == generator.ELEVENLABS_URL
    assert kwargs["headers"]["xi-api-key"] == "key-1"
    assert kwargs["json"]["model_id"] == "music_v1"
    assert kwargs["json"]["composition_plan"]["sections"][0]["lines"] == ["À ơi"]

    monkeypatch.setattr(generator.httpx, "post", lambda url, **kw: httpx.Response(422, text="bad"))
    with pytest.raises(generator.MusicError, match="422"):
        service.record("x", [{"name": "V", "lines": ["a"]}], 10)
    monkeypatch.setattr(generator.httpx, "post", lambda url, **kw: httpx.Response(200))
    with pytest.raises(generator.MusicError, match="empty"):
        service.record("x", [{"name": "V", "lines": ["a"]}], 10)

    def down(url, **kw):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(generator.httpx, "post", down)
    with pytest.raises(generator.MusicError, match="network"):
        service.record("x", [{"name": "V", "lines": ["a"]}], 10)


def test_task_runs_once(conversation, personal, monkeypatch):
    from apps.music import tasks

    monkeypatch.setattr("common.cluster.claim_once", lambda key: False)
    assert tasks.make_and_send_song(1) is None
