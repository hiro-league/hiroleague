"""One ordered lane per sender (Ground B, phase 6): a slow save holds up only its own sender.

- A sender's frames run one at a time, in the order they came; another sender's run beside them.
- A lane holds at most its limit: a frame past it is refused unrun, said once, and room again is said once; an empty
  lane is let go.
- The connection reads on: a sender whose save is slow doesn't hold another's frame. A WhatsApp frame a full lane
  refused gets a tick saying it isn't kept; a phone gets none (it sends again by itself).
- The tick says whether the message is kept.
- A message's attachments and its chat's last time are one save.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk.constants import (
    EVENT_DATA_KEPT,
    EVENT_TYPE_MESSAGE_RECEIVED,
    MESSAGE_TYPE_EVENT,
    MESSAGE_TYPE_MESSAGE,
)
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage

from hirocli.domain.config import Config
from hirocli.domain.conversation_channel import _list_channels
from hirocli.domain.data_store import data_db_path, get_default_user_id
from hirocli.runtime import sender_lanes
from hirocli.runtime.event_hub import CONVERSATION_TURN, EventHub
from hirocli.runtime.extension_manager import ExtensionManager, _Connection
from hirocli.runtime.inbound_pipeline import InboundPipeline
from hirocli.runtime.sender_lanes import SenderLanes

pytestmark = pytest.mark.asyncio


async def _settle(lanes: SenderLanes, *senders: str) -> None:
    for _ in range(500):
        if not any(lanes.held(s) for s in senders):
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the lanes didn't empty")


async def test_a_senders_frames_run_in_order_and_another_sender_runs_beside_them() -> None:
    lanes = SenderLanes()
    ran: list[str] = []
    slow = asyncio.Event()

    async def frame(name: str, wait: asyncio.Event | None = None) -> None:
        if wait is not None:
            await wait.wait()
        ran.append(name)

    lanes.enter("a", frame("a1", slow), name="a1")
    lanes.enter("a", frame("a2"), name="a2")
    lanes.enter("b", frame("b1"), name="b1")
    for _ in range(200):
        if "b1" in ran:
            break
        await asyncio.sleep(0.01)
    assert ran == ["b1"]  # a's slow first frame holds a2, never b
    slow.set()
    await _settle(lanes, "a", "b")
    assert ran == ["b1", "a1", "a2"]
    assert len(lanes._turns) == 0  # empty lanes are let go


async def test_a_full_lane_refuses_unrun_and_says_so_once(monkeypatch: pytest.MonkeyPatch,
                                                          caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(sender_lanes, "LANE_LIMIT", 2)
    caplog.set_level(logging.INFO, logger="EXTENSIONS.LANES")
    lanes = SenderLanes()
    hold = asyncio.Event()
    ran: list[int] = []

    async def frame(n: int) -> None:
        await hold.wait()
        ran.append(n)

    taken = [lanes.enter("a", frame(n), name=f"f{n}") for n in range(4)]
    assert taken == [True, True, False, False]
    full = [r for r in caplog.records if "lane is full" in r.getMessage()]
    assert len(full) == 1 and full[0].levelno == logging.WARNING
    hold.set()
    await _settle(lanes, "a")
    assert lanes.enter("a", frame(9), name="f9") is True
    await _settle(lanes, "a")
    assert ran == [0, 1, 9]  # the refused ones never ran (closed, no "never awaited" warning)
    assert sum("has room again" in r.getMessage() for r in caplog.records) == 1


# -- the connection reads on -----------------------------------------------------------------------------------------


class _Ws:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, text: str) -> None:
        self.sent.append(json.loads(text))


def _conn(channel: str) -> _Connection:
    return _Connection(extension_id="x", name=channel, kind="channel", relays_chat=True, started_by_core=True,
                       info={}, ws=_Ws(), connected_at=datetime.now(UTC), remote="")  # type: ignore[arg-type]


def _frame(channel: str, sender: str, msg_id: str) -> str:
    return UnifiedMessage(message_type=MESSAGE_TYPE_MESSAGE, routing=MessageRouting(
        id=msg_id, channel=channel, direction="inbound", sender_id=sender),
        content=[ContentItem(content_type="text", body="hi")]).model_dump_json()


def _manager(tmp_path: Path) -> ExtensionManager:
    ctx = SimpleNamespace(workspace_path=tmp_path, config=Config(), device_names=SimpleNamespace(resolve=lambda d: d))
    return ExtensionManager(ctx, None)  # type: ignore[arg-type]


async def test_a_slow_save_holds_up_only_its_own_sender(tmp_path: Path) -> None:
    # Awaited one by one: one slow voice note held up every other sender's next message on the connection
    manager = _manager(tmp_path)
    slow = asyncio.Event()
    chat: list[str] = []

    async def to_chat(data: dict[str, Any]) -> None:
        if data["routing"]["id"] == "a1":
            await slow.wait()
        chat.append(data["routing"]["id"])

    manager.set_chat_handler(to_chat)
    conn = _conn("whatsapp")
    for sender, msg_id in (("alice", "a1"), ("alice", "a2"), ("bob", "b1")):
        await asyncio.wait_for(manager._handle_frame(conn, _frame("whatsapp", sender, msg_id)), 1)
    for _ in range(200):
        if chat:
            break
        await asyncio.sleep(0.01)
    assert chat == ["b1"]
    slow.set()
    await _settle(manager._lanes, "alice on whatsapp", "bob on whatsapp")
    assert chat == ["b1", "a1", "a2"]


@pytest.mark.parametrize(("channel", "ticked"), [("whatsapp", True), ("devices", False)])
async def test_a_frame_a_full_lane_refused_is_answered_not_kept_yet(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, channel: str, ticked: bool) -> None:
    monkeypatch.setattr(sender_lanes, "LANE_LIMIT", 1)
    manager = _manager(tmp_path)
    manager._ctx.device_passes = SimpleNamespace(allows=_allows, seen=lambda d: None)
    manager._ctx.device_targeting = SimpleNamespace(connected=lambda d: None)
    hold = asyncio.Event()

    async def to_chat(data: dict[str, Any]) -> None:
        await hold.wait()

    manager.set_chat_handler(to_chat)
    conn = _conn(channel)
    await manager._handle_frame(conn, _frame(channel, "alice", "m1"))
    await manager._handle_frame(conn, _frame(channel, "alice", "m2"))
    sent = conn.ws.sent  # type: ignore[attr-defined]
    if ticked:
        [tick] = sent
        assert tick["event"]["type"] == EVENT_TYPE_MESSAGE_RECEIVED and tick["event"]["ref_id"] == "m2"
        assert tick["event"]["data"][EVENT_DATA_KEPT] is False
    else:
        assert sent == []  # the phone sends it again by itself
    hold.set()
    await _settle(manager._lanes, f"alice on {channel}")


async def _allows(device_id: str) -> bool:
    return True


# -- the tick, and the save ------------------------------------------------------------------------------------------


@pytest.fixture
def ws(tmp_path: Path) -> SimpleNamespace:
    get_default_user_id(tmp_path)
    return SimpleNamespace(path=tmp_path, general=int(_list_channels(tmp_path)[0].id))


@pytest.mark.parametrize("save_fails", [False, True])
async def test_the_tick_says_whether_the_message_is_kept(ws: SimpleNamespace, monkeypatch: pytest.MonkeyPatch,
                                                         save_fails: bool) -> None:
    from hirocli.runtime import inbound_pipeline

    if save_fails:
        async def fails(*_: Any) -> int:
            raise sqlite3.OperationalError("disk I/O error")

        monkeypatch.setattr(inbound_pipeline, "persist_inbound", fails)
    sent: list[UnifiedMessage] = []

    async def emit(msg: UnifiedMessage) -> None:
        sent.append(msg)

    async def turn(event: Any) -> None:
        return None

    hub = EventHub()
    hub.route(CONVERSATION_TURN, turn)
    ctx = SimpleNamespace(workspace_path=ws.path, device_names=SimpleNamespace(resolve=lambda d: d))
    msg = UnifiedMessage(message_type=MESSAGE_TYPE_MESSAGE, routing=MessageRouting(
        id="m1", channel="devices", direction="inbound", sender_id="dev-1",
        metadata={"chat_channel_id": f"server-{ws.general}"}), content=[ContentItem(content_type="text", body="hi")])
    await InboundPipeline(ctx, hub, emit).receive(msg.model_dump(mode="json"))  # type: ignore[arg-type]
    [tick] = [m for m in sent if m.message_type == MESSAGE_TYPE_EVENT]
    assert tick.event is not None and tick.event.data[EVENT_DATA_KEPT] is (not save_fails)


async def test_a_messages_attachments_and_its_chats_time_are_one_save(ws: SimpleNamespace,
                                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    from hirocli.domain import conversation_channel, message_attachments
    from hirocli.domain.message_store import persist_inbound

    saves: list[Any] = []  # the connection each write was made in
    insert, touch = message_attachments.insert_attachment, conversation_channel.update_last_message_at

    def insert_in(*a: Any, **k: Any) -> int:
        saves.append(k.get("conn"))
        return insert(*a, **k)

    def touch_in(*a: Any, **k: Any) -> None:
        saves.append(k.get("conn"))
        touch(*a, **k)

    monkeypatch.setattr(message_attachments, "insert_attachment", insert_in)
    monkeypatch.setattr(conversation_channel, "update_last_message_at", touch_in)
    voice = base64.b64encode(bytes(64)).decode()
    msg = UnifiedMessage(message_type=MESSAGE_TYPE_MESSAGE, routing=MessageRouting(
        id="m1", channel="devices", direction="inbound", sender_id="dev-1",
        metadata={"chat_channel_id": f"server-{ws.general}"}), content=[
            ContentItem(content_type="audio", body=voice, metadata={"mime_type": "audio/m4a"}),
            ContentItem(content_type="audio", body=voice, metadata={"mime_type": "audio/m4a"})])
    await persist_inbound(ws.path, msg)

    assert len(saves) == 3 and saves[0] is not None and all(c is saves[0] for c in saves)  # one save, not three
    with sqlite3.connect(str(data_db_path(ws.path))) as conn:
        attachments = conn.execute("SELECT COUNT(*) FROM message_attachments").fetchone()[0]
        last = conn.execute("SELECT last_message_at FROM channels WHERE id = ?", (ws.general,)).fetchone()[0]
    assert attachments == 2 and last
