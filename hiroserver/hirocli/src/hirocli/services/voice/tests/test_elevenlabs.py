"""ElevenLabs' client against a small server that speaks its protocol: what a text is sent as, the words' times, the
voices a plan can use, and what a refusal says."""

from __future__ import annotations

import asyncio
import base64
import json
import math
import struct
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from hirocli.services.voice import elevenlabs_speech as eleven
from hirocli.services.voice.kit import Word
from hirocli.services.voice.net import VoiceError

PCM = b"".join(struct.pack("<h", int(8000 * math.sin(n / 9))) for n in range(24000))


def _voice(voice_id: str, category: str = "generated", **more: Any) -> dict[str, Any]:
    return {"voice_id": voice_id, "name": voice_id.title(), "category": category, "labels": {"language": "ar"}, **more}


class _ElevenLabs:
    """What it is asked, and what it answers."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.tier: str | None = "free"
        self.refuses = False
        self.voices = [_voice("roger", "premade"), _voice("lib", "professional", sharing={"status": "copied"}),
                       _voice("mine")]

    def answer(self, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        self.asked.append((path, body))
        if path.startswith("/v2/voices"):
            return 200, {"voices": self.voices, "has_more": False}
        if path.startswith("/v1/user"):
            return (200, {"tier": self.tier}) if self.tier else (401, {"detail": {"message": "missing the permission"}})
        if self.refuses:
            return 401, {"detail": {"status": "quota_exceeded", "message": "This request exceeds your quota."}}
        said = body["text"]
        return 200, {"audio_base64": base64.b64encode(PCM).decode(), "alignment": {
            "characters": list(said), "character_start_times_seconds": [n / 10 for n in range(len(said))],
            "character_end_times_seconds": [(n + 1) / 10 for n in range(len(said))]}}


@pytest.fixture
def there(monkeypatch: pytest.MonkeyPatch) -> Iterator[_ElevenLabs]:
    fake = _ElevenLabs()

    class Handler(BaseHTTPRequestHandler):
        def _reply(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            status, body = fake.answer(self.path, json.loads(self.rfile.read(length)) if length else {})
            assert self.headers["xi-api-key"] == "test-key"
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = _reply

        def log_message(self, *_: Any) -> None:
            """Quiet."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(eleven, "BASE", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(eleven, "_voices", {})
    monkeypatch.setattr(eleven, "_voices_lock", asyncio.Lock())
    yield fake
    server.shutdown()
    server.server_close()


def _speak(text: str, style: str = "") -> Any:
    return asyncio.run(eleven.speak(text, api_key="test-key", model="eleven_v4_turbo", voice="mine", style=style))


def test_the_tags_go_before_the_words_and_are_paid_for_but_are_no_words_of_the_clip(there: _ElevenLabs) -> None:
    speech = _speak("Hi there <laugh> you", "[sad]")
    [(path, body)] = there.asked
    assert path == "/v1/text-to-speech/mine/with-timestamps?output_format=pcm_24000"
    assert body == {"text": "[sad] Hi there [laughs] you", "model_id": "eleven_v4_turbo"}
    assert speech.words == (Word("Hi", 600, 800), Word("there", 900, 1400), Word("you", 2400, 2700))
    assert speech.chars == 27 and speech.cost_usd == pytest.approx(27 * 0.00004)
    assert (speech.pcm, speech.rate, speech.seconds) == (PCM, 24000, 1.0)


def test_a_text_with_arabic_in_it_is_said_as_arabic(there: _ElevenLabs) -> None:
    _speak("الـ meeting بكرة")
    assert there.asked[0][1]["language_code"] == "ar"


def test_no_letters_left_says_so_and_is_asked_once(there: _ElevenLabs) -> None:
    there.refuses = True
    with pytest.raises(VoiceError, match="ElevenLabs: This request exceeds your quota"):
        _speak("Hi")
    assert len(there.asked) == 1


@pytest.mark.parametrize(("tier", "ids"), [
    ("free", ["mine", "roger"]), (None, ["mine", "roger"]), ("starter", ["mine", "lib", "roger"])])
def test_only_the_voices_the_plan_can_use_are_listed_the_persons_own_first(there: _ElevenLabs, tier, ids) -> None:
    there.tier = tier
    listed = asyncio.run(eleven.voices("test-key"))
    assert [v["id"] for v in listed] == ids
    assert {v["id"]: v["source"] for v in listed}["roger"] == "studio"


def test_letters_and_times_that_dont_match_are_an_answer_it_cant_read() -> None:
    with pytest.raises(ValueError):
        eleven.words_of({"characters": ["a", "b"], "character_start_times_seconds": [0.0],
                         "character_end_times_seconds": [0.1]})
