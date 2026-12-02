"""An app never deletes its own key on a refusal it doesn't know (Row 1 Ground, "The small fixes").

A small fake core speaks the sign-in's first steps on 127.0.0.1 (a challenge, then ``denied`` with the reason the test
picks). The key is erased only when the core says the app is not paired or its signature is bad; a reason this SDK
doesn't know (a newer core's) keeps the key, shows the core's words and tries again.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
import websockets

from hiro_channel_sdk.constants import (
    EXTENSION_DENIED_BAD_SIGNATURE,
    EXTENSION_DENIED_NOT_PAIRED,
    EXTENSION_FRAME_CHALLENGE,
    EXTENSION_FRAME_DENIED,
)
from hiro_channel_sdk.extension import (
    STATUS_DISCONNECTED,
    STATUS_NOT_PAIRED,
    ExtensionClient,
    ExtensionCredentials,
    ExtensionInfo,
)


class _RefusingCore:
    """Answers every sign-in with ``denied {reason}`` and counts the tries."""

    def __init__(self, reason: str, message: str) -> None:
        self.reason, self.message = reason, message
        self.tries = 0

    async def handle(self, ws: Any) -> None:
        await ws.send(json.dumps({"type": EXTENSION_FRAME_CHALLENGE, "nonce": "00ff" * 16}))
        await ws.recv()  # the app's auth frame
        self.tries += 1
        await ws.send(json.dumps({"type": EXTENSION_FRAME_DENIED, "reason": self.reason, "message": self.message}))


async def _wait_for(predicate: Any, timeout: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.02)


def _paired_folder(tmp_path: Path) -> ExtensionCredentials:
    """An app that paired before: a key and an id on disk."""
    credentials = ExtensionCredentials(tmp_path / "home")
    credentials.private_key()  # makes and keeps the key
    credentials.save_extension_id("ext-1")
    return credentials


async def _refused(tmp_path: Path, reason: str, message: str, until: Any) -> tuple[ExtensionClient, _RefusingCore]:
    core = _RefusingCore(reason, message)
    async with websockets.serve(core.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        client = ExtensionClient(f"ws://127.0.0.1:{port}", ExtensionInfo(name="home"), _paired_folder(tmp_path))
        runner = asyncio.create_task(client.run())
        try:
            await _wait_for(lambda: until(client, core))
        finally:
            await client.stop()
            await runner
    return client, core


def test_a_refusal_the_sdk_doesnt_know_keeps_the_key_shows_why_and_tries_again(tmp_path: Path) -> None:
    seen: list[tuple[str, dict[str, Any]]] = []

    def until(client: ExtensionClient, core: _RefusingCore) -> bool:
        if client.status != "stopped":
            seen.append((client.status, dict(client.status_detail)))
        return core.tries >= 2  # it came back after the first refusal

    asyncio.run(_refused(tmp_path, "version_unsupported", "This core needs a newer HomeHiro.", until))

    folder = tmp_path / "home"
    assert (folder / "extension_key.pem").exists() and (folder / "extension_identity.json").exists()
    assert (STATUS_DISCONNECTED, {"error": "This core needs a newer HomeHiro."}) in seen
    assert all(status != STATUS_NOT_PAIRED for status, _ in seen)


@pytest.mark.parametrize("reason", [EXTENSION_DENIED_NOT_PAIRED, EXTENSION_DENIED_BAD_SIGNATURE])
def test_not_paired_or_a_bad_signature_erases_the_dead_key(tmp_path: Path, reason: str) -> None:
    said: list[str] = []

    def until(client: ExtensionClient, core: _RefusingCore) -> bool:
        if client.status == STATUS_NOT_PAIRED:
            said.append(str(client.status_detail.get("error")))
            return True
        return False

    asyncio.run(_refused(tmp_path, reason, "", until))
    folder = tmp_path / "home"
    assert not (folder / "extension_key.pem").exists() and not (folder / "extension_identity.json").exists()
    assert "Pair it again" in said[0]
