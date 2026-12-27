"""Replies reach people (Ground B, phases 6 and 10): a message's delivery state lives on its row, one place for each way
it goes out, and a place counts as sent only when its plugin said WhatsApp or the gateway took it.

- A reply is saved waiting; its channel's send line takes it (handed over), and the plugin's answer makes it sent; a
  plugin that couldn't send makes it waiting again; a refusal for good makes it refused; no answer makes it unsure,
  never sent again.
- A reply whose channel isn't connected waits, and goes once when the channel is ready (signed in, or WhatsApp back):
  the outbox hands its waiting places to the same send line, and a place is taken once, so none goes twice.
- A waiting reply past its trying time (its answer window, from when it was saved) is expired.
- A reminder's WhatsApp copy that couldn't go waits on its row, and is sent with WhatsApp's send call when it is back.
- The hand-over answers what the plugin said; the SDK's runner turns a plugin's "not now" and "never" into its codes.

The channels are stand-ins: nothing beyond this computer is reached.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk.base import ChannelNotSent, ChannelPlugin, ChannelRefused
from hiro_channel_sdk.constants import DELIVER_NOT_SENT, DELIVER_REFUSED, MESSAGE_TYPE_EVENT, MESSAGE_TYPE_MESSAGE
from hiro_channel_sdk.extension import ExtensionRequestError
from hiro_channel_sdk.models import ChannelInfo, ContentItem, EventPayload, MessageRouting, UnifiedMessage
from hiro_channel_sdk.runner import PluginRunner
from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.timestamps import parse_iso8601_utc, utc_iso, utc_now

from hirocli.domain import reply_delivery, wake_ups
from hirocli.domain.conversation_channel import _list_channels
from hirocli.domain.data_store import data_db_path, get_default_user_id
from hirocli.domain.message_store import persist_inbound, save_message
from hirocli.domain.preferences.models_channels import ChannelsPreferences
from hirocli.domain.preferences.models_chat import ChatPreferences
from hirocli.runtime import speak as speak_module
from hirocli.runtime.extension_manager import ChannelCallError
from hirocli.runtime.graph_event_subscriber import _build_reply_envelope
from hirocli.runtime.outbound_pipeline import OutboundPipeline
from hirocli.runtime.outbound_sink import NOT_CONNECTED, NOT_SENT, REFUSED, TAKEN, UNSURE

pytestmark = pytest.mark.asyncio


class _Sink:
    """A channel's plugin: answers each hand-over with the next scripted answer (taken by default)."""

    def __init__(self, *, connected: bool = True) -> None:
        self.connected = connected
        self.answers: list[str] = []
        self.handed: list[dict[str, Any]] = []
        self.written: list[dict[str, Any]] = []
        self.calls: list[dict[str, Any]] = []
        self.call_fails: str = ""

    async def send_to_channel(self, channel_name: str, message: dict[str, Any]) -> None:
        self.written.append(message)

    async def hand_over(self, channel_name: str, frame: dict[str, Any]) -> str:
        if not self.connected:
            return NOT_CONNECTED
        self.handed.append(frame)
        return self.answers.pop(0) if self.answers else TAKEN

    def channel_connected(self, channel_name: str) -> bool:
        return self.connected

    async def call_channel(self, channel: str, name: str, params: dict[str, Any], *, timeout: float) -> dict[str, Any]:
        if self.call_fails:
            raise ChannelCallError("not sent", self.call_fails)
        self.calls.append(params)
        return {"sent": True}


@pytest.fixture
def ws(tmp_path: Path) -> SimpleNamespace:
    get_default_user_id(tmp_path)
    return SimpleNamespace(path=tmp_path, general=int(_list_channels(tmp_path)[0].id))


def _ctx(path: Path, window_min: int = 15) -> SimpleNamespace:
    chat = ChatPreferences(answer_window_min=window_min)
    return SimpleNamespace(workspace_path=path, device_names=SimpleNamespace(resolve=lambda d: d),
                           preferences=SimpleNamespace(current=SimpleNamespace(chat=chat,
                                                                               channels=ChannelsPreferences())))


def _inbound(general: int, msg_id: str = "wa:1", channel: str = "whatsapp") -> UnifiedMessage:
    return UnifiedMessage(message_type=MESSAGE_TYPE_MESSAGE, routing=MessageRouting(
        id=msg_id, channel=channel, direction="inbound", sender_id="20100@s.whatsapp.net",
        metadata={"chat_channel_id": f"server-{general}", "wa_chat_jid": "20100@s.whatsapp.net"}),
        content=[ContentItem(content_type="text", body="hi")])


async def _reply(ws: SimpleNamespace, inbound: UnifiedMessage, reply_id: str = "reply-1", *,
                 saved: str | None = None, window_min: int = 15) -> UnifiedMessage:
    """A reply as the one way to speak saves it (waiting on its channel, for its answer window), and its frame."""
    await persist_inbound(ws.path, inbound)
    until = (parse_iso8601_utc(saved) if saved else utc_now()) + timedelta(minutes=window_min)
    await save_message(ws.path, external_id=reply_id, channel_id=ws.general, sender_type="agent", sender_id="server",
                       content_type="text", body="Hello!", created_at=saved,
                       metadata={"in_reply_to": inbound.routing.id,
                                 **reply_delivery.waiting(inbound.routing.channel, until=until)})
    return _build_reply_envelope(inbound, "Hello!", reply_id)


def _state(ws: SimpleNamespace, external_id: str) -> str:
    [row] = reply_delivery.places_of(ws.path, external_id).values()
    return row.state


async def _signs_in(pipeline: OutboundPipeline, ws: SimpleNamespace, channel: str) -> int:
    """The channel signs in: its waiting places are due now, and its outbox's round hands them over."""
    reply_delivery.due_now(ws.path, channel, utc_now())
    return await pipeline.resend_waiting(channel)


async def _drain(pipeline: OutboundPipeline) -> None:
    worker = asyncio.create_task(pipeline.run())
    await asyncio.wait_for(pipeline.join(), 5)
    worker.cancel()


async def test_a_reply_counts_as_sent_only_when_its_plugin_took_it(ws: SimpleNamespace) -> None:
    sink = _Sink()
    pipeline = OutboundPipeline(_ctx(ws.path), sink)  # type: ignore[arg-type]
    await pipeline.enqueue(await _reply(ws, _inbound(ws.general)))
    await _drain(pipeline)
    assert _state(ws, "reply-1") == reply_delivery.SENT
    assert len(sink.handed) == 1 and sink.written == []  # a call the plugin answered, not a frame on the socket


@pytest.mark.parametrize(("answer", "state"), [(NOT_SENT, reply_delivery.WAITING), (UNSURE, reply_delivery.UNSURE),
                                               (REFUSED, reply_delivery.REFUSED)])
async def test_what_the_plugin_answered_is_the_rows_state(ws: SimpleNamespace, answer: str, state: str) -> None:
    sink = _Sink()
    sink.answers = [answer]
    pipeline = OutboundPipeline(_ctx(ws.path), sink)  # type: ignore[arg-type]
    await pipeline.enqueue(await _reply(ws, _inbound(ws.general)))
    await _drain(pipeline)
    assert _state(ws, "reply-1") == state


async def test_a_reply_sent_while_its_channel_is_away_goes_once_when_it_is_back(
        ws: SimpleNamespace, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    sink = _Sink(connected=False)
    pipeline = OutboundPipeline(_ctx(ws.path), sink)  # type: ignore[arg-type]
    await pipeline.enqueue(await _reply(ws, _inbound(ws.general)))
    await _drain(pipeline)
    assert _state(ws, "reply-1") == reply_delivery.WAITING and sink.handed == []

    sink.connected = True
    await _signs_in(pipeline, ws, "whatsapp")  # it signed in
    await _signs_in(pipeline, ws, "whatsapp")  # and its WhatsApp came online right after
    assert _state(ws, "reply-1") == reply_delivery.SENT
    [frame] = sink.handed  # once, never twice
    assert frame["routing"]["id"] == "reply-1" and frame["content"][0]["body"] == "Hello!"
    assert frame["routing"]["metadata"]["wa_chat_jid"] == "20100@s.whatsapp.net"  # where its answer goes
    named = [r for r in caplog.records if getattr(r, ATTRIBUTES, {}).get("story.name") == "core.outbox_round"]
    assert named and getattr(named[0], ATTRIBUTES)["story.title"] == "1 messages waiting for whatsapp"


async def test_an_unsure_reply_is_never_sent_again(ws: SimpleNamespace, caplog: pytest.LogCaptureFixture) -> None:
    sink = _Sink()
    sink.answers = [UNSURE]
    pipeline = OutboundPipeline(_ctx(ws.path), sink)  # type: ignore[arg-type]
    await pipeline.enqueue(await _reply(ws, _inbound(ws.general)))
    await _drain(pipeline)
    await _signs_in(pipeline, ws, "whatsapp")
    assert _state(ws, "reply-1") == reply_delivery.UNSURE and len(sink.handed) == 1


async def test_a_reply_past_the_answer_window_is_expired_not_sent(
        ws: SimpleNamespace, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="OUTBOUND")
    sink = _Sink(connected=False)
    pipeline = OutboundPipeline(_ctx(ws.path, window_min=15), sink)  # type: ignore[arg-type]
    await _reply(ws, _inbound(ws.general), saved=utc_iso(utc_now() - timedelta(minutes=16)))
    sink.connected = True
    await _signs_in(pipeline, ws, "whatsapp")
    assert _state(ws, "reply-1") == reply_delivery.EXPIRED and sink.handed == []
    assert any(r.levelno == logging.WARNING and "Expired" in r.getMessage() for r in caplog.records)


async def test_the_waiting_go_oldest_first(ws: SimpleNamespace) -> None:
    sink = _Sink(connected=False)
    pipeline = OutboundPipeline(_ctx(ws.path), sink)  # type: ignore[arg-type]
    for n in range(3):
        await _reply(ws, _inbound(ws.general, msg_id=f"wa:{n}"), reply_id=f"reply-{n}")
    sink.connected = True
    await _signs_in(pipeline, ws, "whatsapp")
    assert [f["routing"]["id"] for f in sink.handed] == ["reply-0", "reply-1", "reply-2"]


async def test_another_channels_waiting_reply_stays(ws: SimpleNamespace) -> None:
    sink = _Sink(connected=False)
    pipeline = OutboundPipeline(_ctx(ws.path), sink)  # type: ignore[arg-type]
    await _reply(ws, _inbound(ws.general))
    sink.connected = True
    await _signs_in(pipeline, ws, "devices")
    assert _state(ws, "reply-1") == reply_delivery.WAITING and sink.handed == []


async def test_a_frame_with_no_delivery_state_is_written_as_before(ws: SimpleNamespace) -> None:
    sink = _Sink()
    pipeline = OutboundPipeline(_ctx(ws.path), sink)  # type: ignore[arg-type]
    await pipeline.enqueue(_build_reply_envelope(_inbound(ws.general), "a voice note's text", "plain-1"))
    await _drain(pipeline)
    assert sink.handed == [] and len(sink.written) == 1


async def test_a_reminders_whatsapp_copy_waits_and_goes_when_whatsapp_is_back(ws: SimpleNamespace) -> None:
    await save_message(ws.path, external_id="reminder:1:x", channel_id=ws.general, sender_type="agent",
                       sender_id="server", content_type="text", body="Dentist at 3 PM",
                       metadata={"sent_to": ["app"], **reply_delivery.waiting("whatsapp", to="201000000000",
                                                                               until=utc_now() + timedelta(hours=10))})
    sink = _Sink()
    pipeline = OutboundPipeline(_ctx(ws.path), sink)  # type: ignore[arg-type]
    await _signs_in(pipeline, ws, "whatsapp")
    # With its id, so WhatsApp's own ids for it are kept on it: a reply to it or an emoji on it finds it
    assert sink.calls == [{"to": "201000000000", "text": "Dentist at 3 PM", "message_id": "reminder:1:x"}]
    with sqlite3.connect(str(data_db_path(ws.path))) as conn:
        metadata = json.loads(conn.execute("SELECT metadata FROM messages WHERE external_id = 'reminder:1:x'")
                              .fetchone()[0])
    assert metadata["places"]["whatsapp"]["state"] == reply_delivery.SENT and metadata["sent_to"] == ["app", "whatsapp"]


async def test_a_reminders_copy_whatsapp_doesnt_answer_is_unsure(ws: SimpleNamespace) -> None:
    await save_message(ws.path, external_id="reminder:2:x", channel_id=ws.general, sender_type="agent",
                       sender_id="server", content_type="text", body="Dentist",
                       metadata=reply_delivery.waiting("whatsapp", to="201000000000",
                                                       until=utc_now() + timedelta(hours=10)))
    sink = _Sink()
    sink.call_fails = "timeout"
    pipeline = OutboundPipeline(_ctx(ws.path), sink)  # type: ignore[arg-type]
    await _signs_in(pipeline, ws, "whatsapp")
    assert _state(ws, "reminder:2:x") == reply_delivery.UNSURE


async def test_taking_a_row_is_once(ws: SimpleNamespace) -> None:
    await _reply(ws, _inbound(ws.general))
    row = reply_delivery.by_external_id(ws.path, "reply-1", "whatsapp")
    assert row is not None
    taken = (row.id, "whatsapp", reply_delivery.HANDED_OVER)
    assert reply_delivery.move(ws.path, *taken, from_state=reply_delivery.WAITING)
    assert not reply_delivery.move(ws.path, *taken, from_state=reply_delivery.WAITING)
    with pytest.raises(ValueError):
        reply_delivery.move(ws.path, row.id, "whatsapp", "lost")
    assert not reply_delivery.move(ws.path, row.id, "devices", reply_delivery.SENT)  # no such place: nothing made


# -- the hand-over call ----------------------------------------------------------------------------------------------


def _manager_answering(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: Any) -> Any:
    from hirocli.domain.config import Config
    from hirocli.runtime.extension_manager import ExtensionManager
    from hirocli.runtime.request_handler import RequestHandler

    ctx = SimpleNamespace(workspace_path=tmp_path, config=Config(extension_host="127.0.0.1"),
                          stop_event=asyncio.Event(), device_names=SimpleNamespace(resolve=lambda d: d),
                          preferences=SimpleNamespace(current=SimpleNamespace(
                              channels=ChannelsPreferences(send_time_limit_s=1))))
    manager = ExtensionManager(ctx, RequestHandler(ctx))  # type: ignore[arg-type]
    monkeypatch.setattr(manager, "_channel", lambda name: SimpleNamespace(extension_id="wa", name=name))

    async def request(extension_id: str, method: str, params: Any = None, *, timeout: float = 0) -> dict[str, Any]:
        if answer == "hang":
            await asyncio.Event().wait()
        if isinstance(answer, Exception):
            raise answer
        return {"taken": True}

    monkeypatch.setattr(manager, "request", request)
    return manager


@pytest.mark.parametrize(("answer", "outcome"), [
    (None, TAKEN),
    (ExtensionRequestError(DELIVER_NOT_SENT, "WhatsApp isn't connected"), NOT_SENT),
    (ExtensionRequestError(DELIVER_REFUSED, "not on WhatsApp"), REFUSED),
    (ExtensionRequestError("timeout", "no answer"), UNSURE),
    (ExtensionRequestError("internal_error", "a bug"), UNSURE),
    (ExtensionRequestError("not_connected", "connection closed"), NOT_CONNECTED),
    ("hang", UNSURE),
])
async def test_the_hand_over_answers_what_the_plugin_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                         answer: Any, outcome: str) -> None:
    manager = _manager_answering(tmp_path, monkeypatch, answer)
    frame = _build_reply_envelope(_inbound(1), "Hello!", "reply-1").model_dump(mode="json")
    assert await manager.hand_over("whatsapp", frame) == outcome


async def test_a_hand_over_with_no_channel_is_not_connected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manager = _manager_answering(tmp_path, monkeypatch, None)
    monkeypatch.setattr(manager, "_channel", lambda name: None)
    assert await manager.hand_over("whatsapp", {}) == NOT_CONNECTED


# -- the SDK's side ---------------------------------------------------------------------------------------------------


class _Plugin(ChannelPlugin):
    def __init__(self, fails: Exception | None = None) -> None:
        self.fails = fails
        self.sent: list[UnifiedMessage] = []

    @property
    def info(self) -> ChannelInfo:
        return ChannelInfo(name="echo", version="0", description="")

    async def on_configure(self, config: dict[str, Any]) -> None: ...

    async def on_start(self) -> None: ...

    async def on_stop(self) -> None: ...

    async def send(self, message: UnifiedMessage) -> None:
        if self.fails is not None:
            raise self.fails
        self.sent.append(message)


@pytest.mark.parametrize(("fails", "code"), [(ChannelNotSent("offline"), DELIVER_NOT_SENT),
                                             (ChannelRefused("blocked"), DELIVER_REFUSED)])
async def test_the_runner_answers_a_plugins_not_now_and_never(tmp_path: Path, fails: Exception, code: str) -> None:
    runner = PluginRunner(_Plugin(fails), "ws://127.0.0.1:1", tmp_path, pairing_code="")
    frame = _build_reply_envelope(_inbound(1), "Hello!", "reply-1").model_dump(mode="json")
    with pytest.raises(ExtensionRequestError) as caught:
        await runner._deliver({"frame": frame})
    assert caught.value.code == code


async def test_a_plugin_that_only_sends_answers_taken_once_it_sent(tmp_path: Path) -> None:
    plugin = _Plugin()
    runner = PluginRunner(plugin, "ws://127.0.0.1:1", tmp_path, pairing_code="")
    frame = _build_reply_envelope(_inbound(1), "Hello!", "reply-1").model_dump(mode="json")
    assert await runner._deliver({"frame": frame}) == {"taken": True}
    assert plugin.sent[0].content[0].body == "Hello!"


async def test_delivery_keeps_a_whatsapp_copy_that_couldnt_go_waiting(ws: SimpleNamespace,
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    # Mind A: a reminder's WhatsApp copy that failed was lost, and the event still counted as sent
    from hiro_commons import switchboard

    from hirocli.domain.people import add_person
    from hirocli.runtime.delivery import TEXT, USER, Delivery
    from hirocli.runtime.event_hub import DUE_REMINDER, SENT

    owner = add_person(ws.path, name="Michel", whatsapp="+20 100 000 0000", role_id="owner")
    with sqlite3.connect(str(data_db_path(ws.path))) as conn:
        conn.execute("UPDATE users SET person_id = ? WHERE id = ?", (owner.person_id, get_default_user_id(ws.path)))
        conn.commit()
    monkeypatch.setattr(speak_module.switchboard, "mode", lambda system: switchboard.REAL)

    async def emit(_frame: Any) -> None: ...

    ctx = _ctx(ws.path)
    ctx.agent_manager = None
    ctx.device_targeting = SimpleNamespace(for_conversation=lambda conversation: [])
    ctx.send_lines = OutboundPipeline(ctx, _Sink(connected=False))  # type: ignore[arg-type]
    event = DUE_REMINDER.event(for_person=owner.person_id, sending_id="reminder:9:x",
                               carries={USER: get_default_user_id(ws.path), TEXT: "Dentist at 3 PM"}, wording=False)
    assert await Delivery(ctx, emit).deliver(event) == SENT  # the core's chat kept it
    row = reply_delivery.by_external_id(ws.path, "reminder:9:x", "whatsapp")
    assert row is not None and (row.state, row.to, row.failures) == (reply_delivery.WAITING, "201000000000", 1)
    assert wake_ups.get(ws.path, "outbox", "whatsapp") is not None  # its outbox tries again


async def test_a_missed_notice_waits_for_its_channel_and_goes_when_it_signs_in(
        ws: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    # The start's sweep sent the notice when Hiro was ready, while WhatsApp, starting beside it, wasn't: it was lost
    from hirocli.runtime import missed_messages
    from hirocli.runtime.missed_messages import MissedMessages

    sink = _Sink(connected=False)
    pipeline = OutboundPipeline(_ctx(ws.path), sink)  # type: ignore[arg-type]
    held = _inbound(ws.general, msg_id="wa:old")
    held.routing.timestamp = utc_now() - timedelta(hours=3)
    pk = await persist_inbound(ws.path, held)
    notices = MissedMessages(_ctx(ws.path), pipeline.enqueue)  # type: ignore[arg-type]
    await notices.miss(held, pk)
    from hirocli.runtime.scheduler import JobRun

    [job] = wake_ups.of_part(ws.path, missed_messages.PART)  # the notice's job, as the runner runs it
    await notices.run_job(JobRun(ws.path, job))
    await _drain(pipeline)
    [row] = reply_delivery.waiting_on(ws.path, "whatsapp")
    assert row.body.startswith("I missed your message") and sink.handed == []

    sink.connected = True
    await _signs_in(pipeline, ws, "whatsapp")
    assert _state(ws, row.external_id) == reply_delivery.SENT
    assert sink.handed[0]["content"][0]["body"] == row.body


# -- one send line per channel ---------------------------------------------------------------------------------------


class _StuckSink(_Sink):
    """A sink whose WhatsApp hand-over hangs until released, as a stuck WhatsApp does."""

    def __init__(self) -> None:
        super().__init__()
        self.release = asyncio.Event()

    async def hand_over(self, channel_name: str, frame: dict[str, Any]) -> str:
        if channel_name == "whatsapp":
            await self.release.wait()
        return await super().hand_over(channel_name, frame)


async def _until(condition: Any, timeout: float = 30.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        assert asyncio.get_running_loop().time() < deadline, "not reached in time"
        await asyncio.sleep(0.01)


async def test_a_stuck_channel_holds_only_its_own_send_line(ws: SimpleNamespace) -> None:
    # One send line for every channel: a stuck WhatsApp held every phone's reply and tick for up to its send limit
    sink = _StuckSink()
    ctx = _ctx(ws.path)
    ctx.device_targeting = SimpleNamespace(for_conversation=lambda conversation: ["phone-1"])
    pipeline = OutboundPipeline(ctx, sink)  # type: ignore[arg-type]
    worker = asyncio.create_task(pipeline.run())
    await pipeline.enqueue(await _reply(ws, _inbound(ws.general, msg_id="wa:1"), "reply-wa"))
    # WhatsApp's line is stuck on its hand-over first, then a phone's reply comes (a fix: under a loaded run the
    # phone's reply was sent before WhatsApp's line had even taken its row)
    await _until(lambda: _state(ws, "reply-wa") == reply_delivery.HANDED_OVER)
    await pipeline.enqueue(await _reply(ws, _inbound(ws.general, msg_id="dev:1", channel="devices"), "reply-dev"))
    await _until(lambda: _state(ws, "reply-dev") == reply_delivery.SENT)
    assert _state(ws, "reply-wa") == reply_delivery.HANDED_OVER  # still stuck: it held only its own line

    sink.release.set()
    await asyncio.wait_for(pipeline.join(), 5)
    worker.cancel()
    assert _state(ws, "reply-wa") == reply_delivery.SENT


async def test_a_full_send_line_keeps_replies_waiting_and_takes_them_when_it_has_room(
        ws: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    from hirocli.runtime import outbound_pipeline

    monkeypatch.setattr(outbound_pipeline, "LINE_LIMIT", 2)
    caplog.set_level(logging.INFO, logger="OUTBOUND")
    sink = _StuckSink()
    pipeline = OutboundPipeline(_ctx(ws.path), sink)  # type: ignore[arg-type]
    worker = asyncio.create_task(pipeline.run())
    ids = [f"reply-{n}" for n in range(5)]
    for n, reply_id in enumerate(ids):
        await pipeline.enqueue(await _reply(ws, _inbound(ws.general, msg_id=f"wa:{n}"), reply_id))
        await asyncio.sleep(0.01)  # the sender takes the first and hangs on it; the line then fills
    await pipeline.enqueue(UnifiedMessage(message_type=MESSAGE_TYPE_EVENT, routing=MessageRouting(
        id="no-row", channel="whatsapp", direction="outbound", sender_id="server"),
        event=EventPayload(type="message.received", ref_id="wa:0")))  # dropped: no row to wait on
    full = [r for r in caplog.records if "send line is full" in r.getMessage()]
    assert len(full) == 1 and full[0].levelno == logging.WARNING  # said once
    assert _state(ws, ids[-1]) == reply_delivery.WAITING

    sink.release.set()
    await asyncio.wait_for(pipeline.join(), 5)
    worker.cancel()
    # With room again, WhatsApp's outbox is due now; its round takes the ones past the limit
    await _until(lambda: wake_ups.get(ws.path, "outbox", "whatsapp") is not None)
    await pipeline.resend_waiting("whatsapp")
    assert [_state(ws, i) for i in ids] == [reply_delivery.SENT] * 5  # the ones past the limit went when it had room
    assert [f["routing"]["id"] for f in sink.handed] == ids  # oldest first, each once
    assert any("has room again" in r.getMessage() for r in caplog.records)
