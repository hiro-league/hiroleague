"""WhatsApp holds each message until the core keeps it (Ground B, phase 6): WhatsApp confirms a message on its own,
before the core has it.

- A message handed to the core is held in a file beside the session until the core's tick says kept.
- One the core answered "not kept yet" stays held and unread, and goes again a moment later.
- At each sign-in, the messages a previous run held go again, oldest first.
- A held file that can't be read is said, and the plugin goes on; past the most it holds, the oldest goes, said once.
- What is held is WhatsApp's message as taken: one the plugin fails to read stays held and goes once it reads; a file
  the release before held (core frames) still goes; one whose sender was taken off the list is let go.

neonize is faked (conftest.py).
"""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from hiro_channel_sdk.constants import (
    EVENT_DATA_ANSWERING,
    EVENT_DATA_KEPT,
    EVENT_TYPE_MESSAGE_RECEIVED,
    MESSAGE_TYPE_EVENT,
)
from hiro_channel_sdk.models import ContentItem, EventPayload, MessageRouting, UnifiedMessage

_MODULES = ("hiro_channel_whatsapp.wa_client", "hiro_channel_whatsapp.plugin")


@pytest.fixture
def plugin_module(monkeypatch: pytest.MonkeyPatch, stub_neonize: None):
    for name in _MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)
    yield importlib.import_module("hiro_channel_whatsapp.plugin")
    for name in _MODULES:
        sys.modules.pop(name, None)


class _Bridge:
    def __init__(self) -> None:
        self.read: list[str] = []
        self.forgotten: list[str] = []

    def mark_read(self, wa_msg_id: str) -> None:
        self.read.append(wa_msg_id)

    def forget_unread(self, wa_msg_id: str) -> None:
        self.forgotten.append(wa_msg_id)

    def set_send_read_receipts(self, on: bool) -> None: ...


class _Warnings:
    """The held store's log, recording its warnings (structlog isn't set up in this lane, so caplog sees none)."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def warning(self, line: str, **_: Any) -> None:
        self.lines.append(line)

    def error(self, line: str, **_: Any) -> None:
        self.lines.append(line)

    def info(self, line: str, **_: Any) -> None: ...


def _channel(plugin_module: Any, session_dir: Path) -> Any:
    plugin = plugin_module.WhatsAppChannel()
    plugin.emitted = []

    async def emit(message: Any) -> None:
        plugin.emitted.append(message)

    plugin.emit = emit
    plugin._bridge = _Bridge()
    plugin._session_db = str(session_dir / "session.db")
    return plugin


async def _signed_in(plugin: Any, plugin_module: Any) -> None:
    await plugin._open_held()
    await plugin._hand_held_again()


def _inbound(msg_id: str = "WA-1") -> dict[str, Any]:
    return {"sender_pn": "201000000002", "sender_jid": "1234567890@lid", "text": "hi", "msg_id": msg_id}


def _tick(core_id: str, *, kept: bool | None, answering: bool = True) -> UnifiedMessage:
    data: dict[str, Any] = {EVENT_DATA_ANSWERING: answering}
    if kept is not None:
        data[EVENT_DATA_KEPT] = kept
    return UnifiedMessage(
        message_type=MESSAGE_TYPE_EVENT,
        routing=MessageRouting(channel="whatsapp", direction="outbound", sender_id="server",
                               recipient_id="1234567890@lid", metadata={"wa_msg_id": core_id.removeprefix("wa-")}),
        event=EventPayload(type=EVENT_TYPE_MESSAGE_RECEIVED, ref_id=core_id, data=data),
    )


def _held_ids(session_dir: Path) -> list[str]:
    path = session_dir / "held.json"
    entries = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    return [entry["routing"]["id"] if "routing" in entry else entry["msg_id"] for entry in entries]


def test_a_message_is_held_until_the_cores_tick_says_kept(plugin_module: Any, tmp_path: Path) -> None:
    async def scenario() -> Any:
        plugin = _channel(plugin_module, tmp_path)
        await plugin.on_configure({"allowed_senders": ["201000000002"]})
        await _signed_in(plugin, plugin_module)
        await plugin._handle_inbound(_inbound())
        assert _held_ids(tmp_path) == ["wa-WA-1"]  # held before the core has it
        await plugin.send(_tick("wa-WA-1", kept=True))
        return plugin

    plugin = asyncio.run(scenario())
    assert _held_ids(tmp_path) == []
    assert plugin._bridge.read == []  # blue ticks wait for the reply


def test_a_tick_from_a_core_before_the_kept_field_counts_as_kept(plugin_module: Any, tmp_path: Path) -> None:
    async def scenario() -> None:
        plugin = _channel(plugin_module, tmp_path)
        await plugin.on_configure({"allowed_senders": ["201000000002"]})
        await _signed_in(plugin, plugin_module)
        await plugin._handle_inbound(_inbound())
        await plugin.send(_tick("wa-WA-1", kept=None))

    asyncio.run(scenario())
    assert _held_ids(tmp_path) == []


def test_a_message_not_kept_yet_stays_held_and_unread_and_goes_again(
        plugin_module: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(plugin_module, "_HAND_AGAIN_AFTER_S", 0.01)

    async def scenario() -> Any:
        plugin = _channel(plugin_module, tmp_path)
        await plugin.on_configure({"allowed_senders": ["201000000002"]})
        await _signed_in(plugin, plugin_module)
        await plugin._handle_inbound(_inbound())
        await plugin.send(_tick("wa-WA-1", kept=False, answering=False))
        for _ in range(200):
            if len(plugin.emitted) == 2:
                break
            await asyncio.sleep(0.01)
        return plugin

    plugin = asyncio.run(scenario())
    assert [m.routing.id for m in plugin.emitted] == ["wa-WA-1", "wa-WA-1"]
    assert _held_ids(tmp_path) == ["wa-WA-1"]
    assert plugin._bridge.read == [] and plugin._bridge.forgotten == []  # unread until the core keeps it


def test_at_sign_in_what_a_previous_run_held_goes_again(plugin_module: Any, tmp_path: Path) -> None:
    # The plugin handed two over while the core was stopping, and was stopped itself before the core kept them
    async def previous_run() -> None:
        plugin = _channel(plugin_module, tmp_path)
        await plugin.on_configure({"allowed_senders": ["201000000002"]})
        await _signed_in(plugin, plugin_module)
        await plugin._handle_inbound(_inbound("WA-1"))
        await plugin._handle_inbound(_inbound("WA-2"))

    async def next_run() -> Any:
        plugin = _channel(plugin_module, tmp_path)
        await plugin.on_configure({"allowed_senders": ["201000000002"]})  # configured before each start, as the runner does
        await _signed_in(plugin, plugin_module)
        return plugin

    asyncio.run(previous_run())
    plugin = asyncio.run(next_run())
    assert [m.routing.id for m in plugin.emitted] == ["wa-WA-1", "wa-WA-2"]
    assert plugin.emitted[0].content[0].body == "hi"


def test_a_held_file_that_cant_be_read_is_said_and_the_plugin_goes_on(
        plugin_module: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from hiro_channel_whatsapp import held

    (tmp_path / "held.json").write_text("{not json", encoding="utf-8")
    warnings = _Warnings()
    monkeypatch.setattr(held, "log", warnings)

    async def scenario() -> Any:
        plugin = _channel(plugin_module, tmp_path)
        await plugin.on_configure({"allowed_senders": ["201000000002"]})
        await _signed_in(plugin, plugin_module)
        await plugin._handle_inbound(_inbound())
        return plugin

    plugin = asyncio.run(scenario())
    assert any("couldn't be read" in line for line in warnings.lines)
    assert len(plugin.emitted) == 1 and _held_ids(tmp_path) == ["wa-WA-1"]


def test_past_the_most_it_holds_the_oldest_goes_said_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from hiro_channel_whatsapp import held

    monkeypatch.setattr(held, "HELD_KEPT", 2)
    warnings = _Warnings()
    monkeypatch.setattr(held, "log", warnings)
    store = held.HeldMessages(tmp_path / "held.json")

    async def scenario() -> None:
        for n in range(4):
            await store.hold(f"m{n}", _inbound(f"m{n}"))

    asyncio.run(scenario())
    assert _held_ids(tmp_path) == ["m2", "m3"]
    assert sum("oldest go" in line for line in warnings.lines) == 1


def test_a_message_the_plugin_fails_to_read_stays_held_and_goes_once_it_reads(
        plugin_module: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Live, Dec 7, 2026: a field read wrong made every message fail after WhatsApp had confirmed it, and it was lost
    errors = _Warnings()
    monkeypatch.setattr(plugin_module, "log", errors)

    def broken(self: Any, inbound: dict[str, Any], kind: str) -> Any:
        raise ValueError("year 58902 is out of range")

    async def run_with_the_bug() -> Any:
        plugin = _channel(plugin_module, tmp_path)
        await plugin.on_configure({"allowed_senders": ["201000000002"]})
        await _signed_in(plugin, plugin_module)
        with monkeypatch.context() as patch:
            patch.setattr(plugin_module.WhatsAppChannel, "_read_inbound", broken)
            await plugin._handle_inbound(_inbound())
        return plugin

    async def run_fixed() -> Any:
        plugin = _channel(plugin_module, tmp_path)
        await plugin.on_configure({"allowed_senders": ["201000000002"]})
        await _signed_in(plugin, plugin_module)
        return plugin

    first = asyncio.run(run_with_the_bug())
    assert first.emitted == [] and _held_ids(tmp_path) == ["wa-WA-1"]
    assert any("couldn't be read" in line for line in errors.lines)
    fixed = asyncio.run(run_fixed())
    assert [m.routing.id for m in fixed.emitted] == ["wa-WA-1"] and fixed.emitted[0].content[0].body == "hi"


def test_a_file_the_release_before_held_still_goes(plugin_module: Any, tmp_path: Path) -> None:
    # That release held the core's frames; a message held when it stopped goes as it is
    frame = UnifiedMessage(routing=MessageRouting(id="wa-OLD", channel="whatsapp", direction="inbound",
                                                  sender_id="1234567890@lid"),
                           content=[ContentItem(content_type="text", body="held before")])
    (tmp_path / "held.json").write_text(json.dumps([frame.model_dump(mode="json")]), encoding="utf-8")

    async def scenario() -> Any:
        plugin = _channel(plugin_module, tmp_path)
        await plugin.on_configure({"allowed_senders": ["201000000002"]})
        await _signed_in(plugin, plugin_module)
        await plugin.send(_tick("wa-OLD", kept=True))
        return plugin

    plugin = asyncio.run(scenario())
    assert [m.routing.id for m in plugin.emitted] == ["wa-OLD"] and plugin.emitted[0].content[0].body == "held before"
    assert _held_ids(tmp_path) == []


def test_a_held_message_whose_sender_was_taken_off_the_list_is_let_go(plugin_module: Any, tmp_path: Path) -> None:
    async def previous_run() -> None:
        plugin = _channel(plugin_module, tmp_path)
        await plugin.on_configure({"allowed_senders": ["201000000002"]})
        await _signed_in(plugin, plugin_module)
        await plugin._handle_inbound(_inbound())

    async def next_run() -> Any:
        plugin = _channel(plugin_module, tmp_path)
        await plugin.on_configure({"allowed_senders": ["201000000009"]})
        await _signed_in(plugin, plugin_module)
        return plugin

    asyncio.run(previous_run())
    plugin = asyncio.run(next_run())
    assert plugin.emitted == [] and _held_ids(tmp_path) == []

