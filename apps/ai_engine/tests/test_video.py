"""The assistant watches videos contacts send: frames + what is said (anh Sơn, 06/12/2026).

Anything that fails falls back to the cover picture, then to the old heart (❤️)."""

import shutil
import subprocess
from pathlib import Path

import httpx
import pytest
from django.test import override_settings

from apps.ai_engine import pipeline, video
from apps.ai_engine.llm import LLMImage, LLMMessage
from apps.ai_engine.models import AIReplyLog
from apps.ai_engine.prompt import attach_videos, build_stable_prompt

pytestmark = pytest.mark.django_db
Outcome = AIReplyLog.Outcome
CLIP = {"href": "https://video-dl.zdn.vn/a.mp4", "thumb": "https://f1.zdn.vn/t.jpg"}
FRAME = LLMImage("image/jpeg", "ZnJhbWU=")
HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _view(**kw):
    return video.VideoView(**kw)


def test_prompt_has_the_video_rule(tenant_a):
    text = build_stable_prompt(tenant_a)
    assert "you have watched it" in text
    assert "never invent what happens between frames" in text


def test_watched_video_goes_to_the_model_with_frames_and_speech(llm, inbound, monkeypatch):
    seen = _view(
        frames=[FRAME, FRAME], transcript="Bố ơi con được điểm 10", duration=12.4, has_audio=True
    )
    watched = []
    monkeypatch.setattr(video, "watch", lambda a: watched.append(a) or seen)
    clip = inbound("", message_type="video", attachment=CLIP)
    run = pipeline.process_inbound_message(clip.pk)
    last = llm.main.calls[0]["messages"][-1]
    assert last.images == (FRAME, FRAME)
    assert "you watched video 1 (12 s)" in last.content
    assert "con được điểm 10" in last.content
    assert watched == [CLIP]
    assert "video_watched" in run.reasons and "video_heart" not in run.reasons


def test_video_with_a_question_is_watched_too(llm, inbound, monkeypatch):
    monkeypatch.setattr(video, "watch", lambda a: _view(frames=[FRAME]))
    inbound("", message_type="video", attachment=CLIP)
    question = inbound("Bố thấy con nhảy được không?")
    pipeline.process_inbound_message(question.pk)
    last = llm.main.calls[0]["messages"][-1]
    assert last.images == (FRAME,) and "It has no sound." in last.content


def test_unwatchable_video_still_gets_a_heart(llm, inbound, monkeypatch):
    monkeypatch.setattr(video, "watch", lambda a: _view())
    clip = inbound("", message_type="video", attachment=CLIP)
    run = pipeline.process_inbound_message(clip.pk)
    assert run.draft == "❤️" and "video_heart" in run.reasons
    assert llm.main.calls == []


@override_settings(AI_VIDEO_ENABLED=False)
def test_switch_off_keeps_the_heart(llm, inbound, monkeypatch):
    monkeypatch.setattr(video, "watch", lambda a: pytest.fail("must not watch"))
    clip = inbound("", message_type="video", attachment=CLIP)
    run = pipeline.process_inbound_message(clip.pk)
    assert run.draft == "❤️" and llm.main.calls == []


def test_unseen_video_next_to_text_is_not_invented(llm, inbound, monkeypatch):
    monkeypatch.setattr(video, "watch", lambda a: _view())
    inbound("", message_type="video", attachment=CLIP)
    text = inbound("Hay không bố?")
    run = pipeline.process_inbound_message(text.pk)
    assert "could not be opened" in llm.main.calls[0]["messages"][-1].content
    assert "video_unseen" in run.reasons


def test_only_the_latest_videos_are_watched(inbound, monkeypatch, settings):
    settings.AI_VIDEO_MAX_PER_TURN = 1
    monkeypatch.setattr(video, "watch", lambda a: _view(frames=[FRAME]))
    a = inbound("", message_type="video", attachment=CLIP)
    b = inbound("", message_type="video", attachment=CLIP)
    assert len(pipeline.watch_videos([a, b])) == 1
    assert pipeline.watch_videos([]) == []


def test_notes_for_thumbnail_and_unclear_sound():
    turns = [LLMMessage("user", "[Video]", (FRAME,))]
    out = attach_videos(
        turns,
        [_view(frames=[FRAME], from_thumbnail=True), _view(frames=[FRAME], has_audio=True)],
    )
    assert "only the cover picture of video 1" in out[-1].content
    assert "could not make out its sound" in out[-1].content
    assert len(out[-1].images) == 3  # the photo already attached is kept
    assert attach_videos(turns, []) == turns
    assert attach_videos([], [_view()]) == []


def test_transcript_is_masked():
    out = attach_videos(
        [LLMMessage("user", "[Video]")],
        [_view(transcript="số thẻ 4111 1111 1111 1111 nhé", has_audio=True)],
    )
    assert "4111 1111 1111 1111" not in out[-1].content


def test_frame_times():
    assert video.frame_times(12, 3) == [2.0, 6.0, 10.0]
    assert video.frame_times(None, 6) == [0.0]
    assert video.frame_times(10, 0) == []


def test_watch_falls_back_to_the_thumbnail(monkeypatch):
    monkeypatch.setattr(video, "ffmpeg_available", lambda: True)
    monkeypatch.setattr(video, "download", lambda url, dest: False)
    monkeypatch.setattr(video, "fetch_image", lambda url: FRAME if url == CLIP["thumb"] else None)
    view = video.watch(CLIP)
    assert view.from_thumbnail and view.frames == [FRAME] and view.seen


def test_watch_without_anything(monkeypatch):
    monkeypatch.setattr(video, "fetch_image", lambda url: None)
    assert not video.watch(None).seen
    assert not video.watch({"href": "https://evil.example/a.mp4"}).seen


def test_watch_never_raises(monkeypatch):
    monkeypatch.setattr(video, "ffmpeg_available", lambda: True)

    def boom(url, dest):
        raise RuntimeError("disk full")

    monkeypatch.setattr(video, "download", boom)
    monkeypatch.setattr(video, "fetch_image", lambda url: None)
    assert not video.watch(CLIP).seen


def _client(handler):
    real = httpx.Client

    def make(**kw):
        return real(transport=httpx.MockTransport(handler), **kw)

    return make


@pytest.mark.parametrize(
    "status,ctype,body,ok",
    [
        (200, "video/mp4", b"x" * 10, True),
        (200, "application/octet-stream", b"x", True),
        (200, "text/html", b"<html>", False),
        (404, "video/mp4", b"", False),
        (200, "video/mp4", b"x" * 2000, False),  # over the size limit
        (200, "video/mp4", b"", False),
    ],
)
def test_download_limits(monkeypatch, settings, tmp_path, status, ctype, body, ok):
    settings.AI_VIDEO_MAX_BYTES = 1000
    monkeypatch.setattr(
        video.httpx,
        "Client",
        _client(lambda req: httpx.Response(status, headers={"content-type": ctype}, content=body)),
    )
    assert video.download(CLIP["href"], tmp_path / "v") is ok


def test_download_network_error_and_bad_host(monkeypatch, tmp_path):
    def fail(req):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(video.httpx, "Client", _client(fail))
    assert video.download(CLIP["href"], tmp_path / "v") is False
    assert video.download("https://evil.example/a.mp4", tmp_path / "v") is False


def test_speech_without_a_transcriber(monkeypatch, tmp_path):
    monkeypatch.setattr(video, "_transcriber", lambda: None)
    assert video.extract_speech(tmp_path / "missing", tmp_path) == ""


def test_run_handles_a_missing_program():
    assert video._run(["definitely-not-a-program-xyz"], timeout=5) is None


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_real_ffmpeg_frames_and_speech(monkeypatch, settings, tmp_path):
    settings.AI_VIDEO_FRAMES = 3
    clip = tmp_path / "clip.mp4"
    subprocess.run(  # noqa: S603
        [  # noqa: S607
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=240x320:rate=10",
            "-f", "lavfi", "-i", "sine=frequency=440", "-t", "3", "-c:v", "libx264",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-y", str(clip),
        ],
        check=True,
    )  # fmt: skip
    heard = []

    def transcribe(audio, media_type):
        heard.append((len(audio), media_type))
        return "  xin   chào  "

    monkeypatch.setattr(video, "_transcriber", lambda: transcribe)
    monkeypatch.setattr(
        video, "download", lambda url, dest: Path(dest).write_bytes(clip.read_bytes()) > 0
    )
    view = video.watch(CLIP)
    assert len(view.frames) == 3 and view.frames[0].media_type == "image/jpeg"
    assert view.frames[0].data.startswith("/9j/")  # a JPEG
    assert view.duration and 2.5 < view.duration < 3.5
    assert view.has_audio and view.transcript == "xin chào"
    assert heard and heard[0][1] == "audio/ogg" and heard[0][0] > 0


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_real_ffmpeg_broken_file_and_failing_transcriber(monkeypatch, tmp_path):
    broken = tmp_path / "broken"
    broken.write_bytes(b"not a video")
    assert video.probe(broken) == (None, False)
    assert video.extract_frames(broken, tmp_path, None) == []

    def fail(audio, media_type):
        raise RuntimeError("stt down")

    monkeypatch.setattr(video, "_transcriber", lambda: fail)
    assert video.extract_speech(broken, tmp_path) == ""
