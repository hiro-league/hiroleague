"""A voice or photo message's address is never fetched (Ground B): a paired phone could make the core visit any address
on the house's network, and learn from the error what answers there. Only the transcribe and describe commands, which
name an address on purpose, pass one."""

from __future__ import annotations

import asyncio
import base64
from unittest.mock import patch

import pytest

from hirocli.services.stt import service as stt
from hirocli.services.vision_service import VisionService


def test_a_messages_address_is_refused_without_a_visit() -> None:
    with patch("urllib.request.urlopen") as visit:
        with pytest.raises(ValueError, match="isn't fetched"):
            stt._resolve_audio_bytes("http://192.168.1.1/admin")
    visit.assert_not_called()


def test_the_audio_itself_still_works() -> None:
    clip = base64.b64encode(b"audio").decode()
    assert stt._resolve_audio_bytes(clip) == b"audio"
    assert stt._resolve_audio_bytes(f"data:audio/mp4;base64,{clip}") == b"audio"


def test_the_transcribe_command_may_name_an_address() -> None:
    with patch("urllib.request.urlopen") as visit:
        visit.return_value.__enter__.return_value.read.return_value = b"audio"
        assert stt._resolve_audio_bytes("https://example.com/clip.m4a", allow_url=True) == b"audio"


def test_a_photo_messages_address_is_refused() -> None:
    vision = VisionService.__new__(VisionService)
    with pytest.raises(ValueError, match="isn't used"):
        asyncio.run(vision.describe("http://192.168.1.1/camera.jpg"))
