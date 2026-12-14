"""The sounds of words for Hiro's mouth (``services/voice/sounds.py``, ``/api/voice/sounds``)."""

from __future__ import annotations

import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from hirocli.admin_svelte.routes import voice as route
from hirocli.services.voice import sounds
from hirocli.services.voice.sounds import SoundsError, sounds_of, voice_for


def test_the_voice_follows_the_words_letters() -> None:
    assert voice_for("hello,") == "en-us"
    assert voice_for("كيف") == "ar"
    assert voice_for("привет") == "ru"
    assert voice_for("16") == "en-us"  # numbers are read in English
    assert voice_for("—") is None


def test_each_word_gets_its_sounds_in_its_own_language() -> None:
    got = sounds_of(["wonderful", "news!", "كيف", "—"])
    assert len(got) == 4
    assert "ʌ" in got[0] and "uː" in got[1]
    assert got[2].startswith("k") and "a" in got[2]
    assert got[3] == ""  # nothing to say


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(route.voice_router, prefix="/api")
    return TestClient(app)


def test_the_route_answers_one_sound_per_word(client: TestClient) -> None:
    res = client.post("/api/voice/sounds", json={"words": ["Hi,", "Misho."]})
    assert res.status_code == 200
    assert len(res.json()["sounds"]) == 2


def test_espeak_not_loading_is_said_in_words_and_logged_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(_words: list[str]) -> list[str]:
        raise SoundsError("The sounds of words can't be read: eSpeak NG didn't load.")

    monkeypatch.setattr(sounds, "sounds_of", broken)
    caplog.set_level(logging.WARNING)
    res = client.post("/api/voice/sounds", json={"words": ["Hi"]})
    assert res.status_code == 503
    assert res.json() == {"detail": "The sounds of words can't be read: eSpeak NG didn't load."}
    assert [r.levelno for r in caplog.records if "sounds of words" in r.getMessage()] == [logging.WARNING]


def test_too_many_words_are_refused(client: TestClient) -> None:
    assert client.post("/api/voice/sounds", json={"words": ["a"] * 401}).status_code == 422
