"""A voice on a PC in the home (VoxCPM2 through audio.cpp): the clips it copies, what the server is asked, what happens
when it is off, and when its graphics memory is given back."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import struct
import threading
import wave
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from hirocli.domain.preferences import VoiceProfile, WorkspacePreferences
from hirocli.services.ai_ask import local_servers
from hirocli.services.ai_ask.gate import Payer
from hirocli.services.voice import audio, engine, first_to_speak, saved_voices
from hirocli.services.voice.home_memory import free_unused, used_by_replies
from hirocli.services.voice.kit import Speech
from hirocli.services.voice.net import VoiceError
from hirocli.services.voice.providers import Reach

PAYER = Payer("try_it")
AT_HOME = {"label": "Home", "model": "audio_cpp:voxcpm2", "voice": "clip-0"}
GEMINI = {"label": "Gemini", "model": "google:gemini-3.8-flash-tts", "voice": "kore"}


def _wav(seconds: float, rate: int = 48000) -> bytes:
    held = io.BytesIO()
    with wave.open(held, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(n / 9))) for n in range(round(seconds * rate))))
    return held.getvalue()


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[str, dict[str, Any]]]]:
    """audio.cpp's server: what it was asked, in order."""
    asked: list[tuple[str, dict[str, Any]]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            asked.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            data = _wav(0.5) if self.path == "/v1/audio/speech" else b'{"unloaded": ["voxcpm2"], "not_found": []}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_: Any) -> None:
            """Quiet."""

    there = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=there.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{there.server_port}"
    monkeypatch.setattr(engine, "local_server_url", lambda *a, **k: address)
    monkeypatch.setattr(local_servers, "local_server_url", lambda *a, **k: address)
    local_servers.forget_all()
    yield asked
    local_servers.forget_all()
    there.shutdown()
    there.server_close()


def _profile(**fields: Any) -> VoiceProfile:
    return VoiceProfile.model_validate({**AT_HOME, **fields})


def test_a_clip_is_kept_as_a_voice_until_it_is_deleted(tmp_path: Path) -> None:
    mp3 = audio.to_mp3(audio.wav_to_pcm(_wav(4.0, 24000))[0])
    kept = saved_voices.add(tmp_path, "  Warm   man ", "Good evening.", mp3)
    [listed] = saved_voices.all_voices(tmp_path)
    assert listed == kept and (kept.name, kept.words) == ("Warm man", "Good evening.")
    pcm, rate = audio.wav_to_pcm(kept.wav.read_bytes())
    assert rate == 24000 and audio.pcm_seconds(pcm, rate) == pytest.approx(4.0, abs=0.1)
    saved_voices.delete(tmp_path, kept.id)
    assert saved_voices.all_voices(tmp_path) == []
    with pytest.raises(VoiceError, match="isn't here anymore"):
        saved_voices.get(tmp_path, kept.id)


@pytest.mark.parametrize(("name", "clip", "words"), [
    ("Man", b"not a sound", "no sound the core can read"), ("Man", _wav(1.0), "1 s long"), (" ", _wav(4.0), "needs a name")],
    ids=["no sound", "too short", "no name"])
def test_a_clip_that_cant_be_a_voice_says_why(tmp_path: Path, name: str, clip: bytes, words: str) -> None:
    with pytest.raises(VoiceError, match=words):
        saved_voices.add(tmp_path, name, "", clip)
    assert saved_voices.all_voices(tmp_path) == []


def test_a_voices_id_never_leads_out_of_its_folder(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "x.json").write_text('{"name": "x"}', encoding="utf-8")
    with pytest.raises(VoiceError):
        saved_voices.get(tmp_path, "../x")


def test_a_voice_told_something_is_copied_by_its_sound_else_by_its_words_too(tmp_path: Path, server) -> None:
    voice = saved_voices.add(tmp_path, "Man", "Good evening.", _wav(4.0))
    told = _profile(voice=voice.id, style="Egyptian Arabic, everyday Cairo dialect")
    speech = asyncio.run(engine.synthesize(tmp_path, told, "أهلا <laugh>", PAYER))
    asyncio.run(engine.synthesize(tmp_path, _profile(voice=voice.id), "Hello", PAYER))
    (path, first), (_, second) = server
    assert path == "/v1/audio/speech" and (first["model"], first["input"]) == (
        "voxcpm2", "(Egyptian Arabic, everyday Cairo dialect)أهلا")
    assert base64.b64decode(first["voice_ref"]["data"]) == voice.wav.read_bytes() and "reference_text" not in first
    assert second["input"] == "Hello" and second["reference_text"] == "Good evening."
    assert (speech.rate, speech.seconds, speech.cost_usd, speech.words) == (48000, 0.5, 0.0, ())


def test_with_the_pc_off_the_fallback_speaks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    voice = saved_voices.add(tmp_path, "Man", "", _wav(4.0))
    # Port 9 answers nothing here
    monkeypatch.setattr(engine, "reach", lambda path, provider: Reach(path, address="http://127.0.0.1:9"))

    async def gemini(text: str, **_: Any) -> Speech:
        return Speech(b"\x01\x00" * 2400, 24000, 0.1, 0.001, True)

    monkeypatch.setattr("hirocli.services.voice.gemini_speech.speak", gemini)
    profiles = {"home": _profile(voice=voice.id, fallback="gemini"), "gemini": VoiceProfile.model_validate(GEMINI)}
    pid, profile, speech = asyncio.run(first_to_speak(
        profiles, "home", lambda _pid, p: engine.synthesize(tmp_path, p, "Hello", PAYER)))
    assert (pid, profile.label, speech.rate) == ("gemini", "Gemini", 24000)
    with pytest.raises(VoiceError, match="is it running"):
        asyncio.run(engine.synthesize(tmp_path, profiles["home"], "Hello", PAYER))


def test_none_that_can_speak_says_what_was_wrong_with_the_one_picked() -> None:
    async def say(pid: str, _profile: VoiceProfile) -> None:
        raise VoiceError(f"{pid} can't")

    profiles = {"home": _profile(fallback="gemini"), "gemini": VoiceProfile.model_validate(GEMINI)}
    with pytest.raises(VoiceError, match="home can't"):
        asyncio.run(first_to_speak(profiles, "home", say))


def _prefs(**voice: Any) -> WorkspacePreferences:
    return WorkspacePreferences.model_validate({"voice": {
        "profiles": {"home": AT_HOME, "gemini": {**GEMINI, "fallback": "home"}, "alone": GEMINI}, "hiro_profile": "home", **voice}})


def test_its_memory_is_given_back_once_no_reply_is_spoken_with_it(tmp_path: Path, server) -> None:
    async def run(prefs: WorkspacePreferences) -> list[str]:
        server.clear()
        local_servers.loaded(tmp_path, "audio_cpp", "voxcpm2")
        await free_unused(tmp_path, prefs, None)
        return [path for path, _ in server]

    freed = ["/v1/tasks/unload_models"]
    off = _prefs()
    off.media.output.voice = False
    assert used_by_replies(_prefs(hiro_profile="gemini")) == {"google", "audio_cpp"}  # its fallback speaks with it
    assert asyncio.run(run(_prefs())) == [] and asyncio.run(run(_prefs(hiro_profile="gemini"))) == []
    for prefs in (off, _prefs(replies_with="text"), _prefs(hiro_profile="alone"), _prefs(hiro_profile=None)):
        assert asyncio.run(run(prefs)) == freed
    assert server[0][1] == {"model_ids": ["voxcpm2"]}


def test_it_is_unloaded_after_its_own_idle_minutes(tmp_path: Path, server, monkeypatch: pytest.MonkeyPatch) -> None:
    now = [1000.0]
    monkeypatch.setattr(local_servers.time, "monotonic", lambda: now[0])
    local_servers.loaded(tmp_path, "audio_cpp", "voxcpm2")
    now[0] += 4 * 60
    assert asyncio.run(local_servers.unload_idle(tmp_path, {}, set(), None)) == []
    now[0] += 2 * 60
    assert asyncio.run(local_servers.unload_idle(tmp_path, {}, set(), None)) == ["audio_cpp:voxcpm2"]
