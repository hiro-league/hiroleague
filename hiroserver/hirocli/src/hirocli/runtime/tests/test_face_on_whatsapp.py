"""Hiro's face after its WhatsApp message: drawn and sent to the same chat when the rule says so; a face that can't be
drawn leaves the message as it went. The browser and WhatsApp are stood in for (the recorder's drawing is seen on the
PC, a real send is Michel's to approve)."""

from __future__ import annotations

import asyncio
import base64
import logging
from types import SimpleNamespace
from typing import Any

import pytest

from hiro_commons import switchboard

from hirocli.domain import reply_delivery
from hirocli.domain.preferences.models_feelings import FeelingsPreferences
from hirocli.runtime import face_on_whatsapp
from hirocli.runtime.face_on_whatsapp import FaceOnWhatsApp, chat_of, wants_browser
from hirocli.services.face import browser, recorder

JPEG = b"\xff\xd8\xff picture"


class _WhatsApp:
    """WhatsApp's send, standing in: keeps what it was asked to send."""

    def __init__(self, state: str = reply_delivery.SENT) -> None:
        self.sent: list[tuple[str, str, str, dict[str, Any]]] = []
        self.state = state

    async def __call__(self, to: str, words: str, sending_id: str, media: Any) -> Any:
        self.sent.append((to, words, sending_id, dict(media)))
        return SimpleNamespace(state=self.state)


def _faces(whatsapp: _WhatsApp, level: float | None = None) -> FaceOnWhatsApp:
    feelings = FeelingsPreferences() if level is None else FeelingsPreferences(whatsapp_face_strength=level)
    ctx = SimpleNamespace(config=SimpleNamespace(admin_port=7383), workspace_path="unused",
                          preferences=SimpleNamespace(current=SimpleNamespace(feelings=feelings)))
    return FaceOnWhatsApp(ctx, whatsapp)  # type: ignore[arg-type]


async def _drained(faces: FaceOnWhatsApp) -> None:
    await asyncio.gather(*faces._jobs)  # noqa: SLF001 — the test waits for the background faces


def test_a_chat_is_the_same_however_it_is_written() -> None:
    assert chat_of("201001234567@s.whatsapp.net") == "201001234567"
    assert chat_of("201001234567:86@s.whatsapp.net") == "201001234567"
    assert chat_of("+20 100 123 4567") == "201001234567"


@pytest.mark.asyncio
async def test_a_strong_feeling_sends_its_face_to_the_same_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    drawn: list[tuple[str, str, float]] = []

    async def picture(page: str, feeling: str, strength: float, **_: Any) -> bytes:
        drawn.append((page, feeling, strength))
        return JPEG

    monkeypatch.setattr(recorder, "picture", picture)
    whatsapp = _WhatsApp()
    faces = _faces(whatsapp)
    faces.after_sent("201001234567@s.whatsapp.net", {"feeling": "happy", "strength": 0.95}, "msg-1")
    await _drained(faces)
    assert drawn == [("http://127.0.0.1:7383/face-bare", "happy", 0.95)]
    assert whatsapp.sent == [("201001234567@s.whatsapp.net", "", "msg-1-face",
                              {"image_b64": base64.b64encode(JPEG).decode("ascii")})]


@pytest.mark.asyncio
async def test_weak_neutral_and_repeated_faces_dont_go(monkeypatch: pytest.MonkeyPatch) -> None:
    async def picture(*_: Any, **__: Any) -> bytes:
        return JPEG

    monkeypatch.setattr(recorder, "picture", picture)
    whatsapp = _WhatsApp()
    faces = _faces(whatsapp)
    faces.after_sent("2010", {"feeling": "happy", "strength": 0.5}, "weak")
    faces.after_sent("2010", {"feeling": "neutral", "strength": 1.0}, "neutral")
    faces.after_sent("2010", None, "none")
    faces.after_sent("2010", {"feeling": "concerned", "strength": 0.95}, "first")
    faces.after_sent("+20 10", {"feeling": "concerned", "strength": 0.9}, "again")  # the same chat, the same face
    await _drained(faces)
    assert [sent[2] for sent in whatsapp.sent] == ["first-face"]


@pytest.mark.asyncio
async def test_a_core_without_the_browser_says_so_once_and_sends_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def picture(*_: Any, **__: Any) -> bytes:
        raise recorder.FaceUnavailable("the browser that draws Hiro's face can't start")

    monkeypatch.setattr(recorder, "picture", picture)
    caplog.set_level(logging.WARNING)
    whatsapp = _WhatsApp()
    faces = _faces(whatsapp)
    faces.after_sent("2010", {"feeling": "happy", "strength": 0.9}, "a")
    await _drained(faces)
    faces.after_sent("2011", {"feeling": "happy", "strength": 0.9}, "b")
    await _drained(faces)
    assert whatsapp.sent == []
    warned = [r for r in caplog.records if "isn't sent on WhatsApp" in r.getMessage()]
    assert len(warned) == 1
    assert warned[0].levelno == logging.WARNING


@pytest.mark.asyncio
async def test_a_face_that_fails_to_draw_is_a_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def picture(*_: Any, **__: Any) -> bytes:
        raise recorder.FaceFailed("The browser drawing Hiro's face stopped before the picture was taken")

    monkeypatch.setattr(recorder, "picture", picture)
    caplog.set_level(logging.WARNING)
    whatsapp = _WhatsApp()
    faces = _faces(whatsapp)
    faces.after_sent("2010", {"feeling": "concerned", "strength": 0.9}, "c")
    await _drained(faces)
    assert whatsapp.sent == []
    assert any(r.levelno == logging.WARNING and "wasn't drawn" in r.getMessage() for r in caplog.records)


def test_a_face_that_waits_and_never_comes_is_let_go() -> None:
    faces = _faces(_WhatsApp())
    for n in range(face_on_whatsapp._AWAITED_MOST + 5):  # noqa: SLF001
        faces.awaits(f"m-{n}")
    assert len(faces._awaited) == face_on_whatsapp._AWAITED_MOST  # noqa: SLF001
    faces.picked("m-0", {"feeling": "happy", "strength": 1.0})  # let go: nothing is said of it
    faces.awaits("none")
    faces.after_sent("2010", {}, "none")
    faces.picked("none", None)  # no feeling: no face, and it waits no longer
    assert "none" not in faces._awaited and not faces._jobs  # noqa: SLF001


@pytest.mark.asyncio
async def test_the_owners_level_decides_which_faces_go(monkeypatch: pytest.MonkeyPatch) -> None:
    async def picture(*_: Any, **__: Any) -> bytes:
        return JPEG

    monkeypatch.setattr(recorder, "picture", picture)
    whatsapp = _WhatsApp()
    faces = _faces(whatsapp, level=0.6)
    faces.after_sent("2010", {"feeling": "affectionate", "strength": 0.62}, "warm")
    await _drained(faces)
    assert [sent[2] for sent in whatsapp.sent] == ["warm-face"]


def test_only_a_core_with_real_whatsapp_switched_on_wants_the_browser() -> None:
    assert wants_browser(switchboard.REAL, whatsapp_on=True)
    assert not wants_browser(switchboard.FAKE, whatsapp_on=True)  # a dev environment's stand-in
    assert not wants_browser(switchboard.REAL, whatsapp_on=False)


def _whatsapp_is(monkeypatch: pytest.MonkeyPatch, mode: str, on: bool) -> None:
    monkeypatch.setattr(switchboard, "mode", lambda _system: mode)
    monkeypatch.setattr(face_on_whatsapp, "load_channel_config",
                        lambda _path, _name: SimpleNamespace(enabled=on))


@pytest.mark.asyncio
async def test_with_real_whatsapp_the_browser_is_fetched_and_started_at_the_start(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    done: list[str] = []

    async def fetch() -> bool:
        done.append("fetched")
        return True

    async def starts() -> None:
        done.append("started")

    _whatsapp_is(monkeypatch, switchboard.REAL, on=True)
    monkeypatch.setattr(browser, "fetch", fetch)
    monkeypatch.setattr(recorder, "starts", starts)
    caplog.set_level(logging.INFO)
    faces = _faces(_WhatsApp())
    faces.start()
    await faces._browser  # type: ignore[misc]  # noqa: SLF001 — the test waits for the background start
    assert done == ["fetched", "started"]
    assert any(r.levelno == logging.INFO and "is ready" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_a_dev_environment_never_fetches_the_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fetch() -> bool:
        raise AssertionError("no download where WhatsApp is a stand-in")

    _whatsapp_is(monkeypatch, switchboard.FAKE, on=True)
    monkeypatch.setattr(browser, "fetch", fetch)
    faces = _faces(_WhatsApp())
    faces.start()
    await faces._browser  # type: ignore[misc]  # noqa: SLF001


@pytest.mark.asyncio
async def test_a_failed_download_is_a_warning_and_faces_are_still_tried(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def fetch() -> bool:
        raise browser.BrowserNotFetched("Download failure, code=1")

    drawn: list[str] = []

    async def picture(_page: str, feeling: str, *_: Any, **__: Any) -> bytes:
        drawn.append(feeling)
        return JPEG

    _whatsapp_is(monkeypatch, switchboard.REAL, on=True)
    monkeypatch.setattr(browser, "fetch", fetch)
    monkeypatch.setattr(recorder, "picture", picture)
    caplog.set_level(logging.WARNING)
    faces = _faces(_WhatsApp())
    faces.start()
    faces.after_sent("2010", {"feeling": "happy", "strength": 0.9}, "m")  # waits for the download, then tries
    await _drained(faces)
    assert drawn == ["happy"]
    warned = [r for r in caplog.records if "wasn't downloaded" in r.getMessage()]
    assert len(warned) == 1
    assert warned[0].levelno == logging.WARNING


@pytest.mark.asyncio
async def test_missing_libraries_at_the_start_are_a_warning_that_says_what_to_do(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def fetch() -> bool:
        return False

    async def starts() -> None:
        raise recorder.FaceUnavailable(recorder.unavailable_words("Host system is missing dependencies"))

    _whatsapp_is(monkeypatch, switchboard.REAL, on=True)
    monkeypatch.setattr(browser, "fetch", fetch)
    monkeypatch.setattr(recorder, "starts", starts)
    caplog.set_level(logging.WARNING)
    faces = _faces(_WhatsApp())
    faces.start()
    await faces._browser  # type: ignore[misc]  # noqa: SLF001
    assert any(r.levelno == logging.WARNING and "sudo hiro service install" in r.getMessage() for r in caplog.records)


def test_a_failing_face_decision_never_fails_the_message(caplog: pytest.LogCaptureFixture) -> None:
    # A core whose settings can't be read: the message was sent, and stays sent; the failure is logged
    faces = FaceOnWhatsApp(SimpleNamespace(preferences=None), _WhatsApp())  # type: ignore[arg-type]
    caplog.set_level(logging.ERROR)
    faces.after_sent("2010", {"feeling": "happy", "strength": 0.9}, "m")
    assert any(r.levelno == logging.ERROR and "went without it" in r.getMessage() for r in caplog.records)
