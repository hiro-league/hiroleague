"""Messages are never lost (Hiro Row 1 - Ground, phase 2): a chat message is in the database before its tick goes out;
it is answered while it is young (waiting for Hiro while the core starts); an older one, or one a stop cut off, is
reported once per conversation as missed (Michel, Dec 3, 2026)."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk.constants import EVENT_DATA_ANSWERING, EVENT_DATA_KEPT, MESSAGE_TYPE_MESSAGE
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons.sqlite import Busy
from hiro_commons.timestamps import utc_now

from hirocli.domain.conversation_channel import _list_channels
from hirocli.domain.data_store import data_db_path, get_default_user_id
from hirocli.domain.message_store import patch_message_metadata, persist_inbound
from hirocli.runtime import agent_manager as am
from hirocli.runtime import inbound_pipeline, missed_messages
from hirocli.runtime.event_hub import CONVERSATION_TURN, EventHub
from hirocli.runtime.inbound_pipeline import InboundPipeline
from hirocli.runtime.missed_messages import MissedMessages, notice_words, within_window
from hirocli.runtime.running_work import RunningWork


@pytest.fixture
def workspace(tmp_path: Path) -> SimpleNamespace:
    """No family list yet, so a paired device writes as the owner, in the seeded General."""
    get_default_user_id(tmp_path)
    return SimpleNamespace(path=tmp_path, general=_list_channels(tmp_path)[0])


def _from_device(channel_id: int, *, msg_id: str = "msg-1", text: str = "hi",
                 sent: datetime | None = None) -> UnifiedMessage:
    routing = MessageRouting(id=msg_id, channel="devices", direction="inbound", sender_id="dev-1",
                             metadata={"chat_channel_id": f"server-{channel_id}"})
    if sent is not None:
        routing.timestamp = sent
    return UnifiedMessage(message_type=MESSAGE_TYPE_MESSAGE, routing=routing,
                          content=[ContentItem(content_type="text", body=text)])


def _kept(path: Path, msg_id: str) -> int:
    with sqlite3.connect(str(data_db_path(path))) as conn:
        return conn.execute("SELECT COUNT(*) FROM messages WHERE external_id = ?", (msg_id,)).fetchone()[0]


def _agent(path: Path, msg_id: str) -> dict[str, Any]:
    with sqlite3.connect(str(data_db_path(path))) as conn:
        row = conn.execute("SELECT metadata FROM messages WHERE external_id = ?", (msg_id,)).fetchone()
    return json.loads(row[0]).get("agent", {})


def _notices(path: Path) -> list[str]:
    with sqlite3.connect(str(data_db_path(path))) as conn:
        rows = conn.execute("SELECT body FROM messages WHERE sender_type = 'agent' ORDER BY id").fetchall()
    return [r[0] for r in rows]


# -- saved before the tick -------------------------------------------------------------------------------------------


class _Path:
    """What the pipeline does with a chat message, in order: each tick with the rows kept when it went out and whether
    it says Hiro answers, and each turn with the row it was handed."""

    def __init__(self, workspace_path: Path) -> None:
        self.workspace_path = workspace_path
        self.ticks: list[tuple[int, bool]] = []
        self.turns: list[int | None] = []

    async def emit(self, msg: UnifiedMessage) -> None:
        assert msg.event is not None
        self.ticks.append((_kept(self.workspace_path, str(msg.event.ref_id)), msg.event.data[EVENT_DATA_ANSWERING]))

    async def run(self, msg: UnifiedMessage, *, inbound_pk: int | None) -> None:
        self.turns.append(inbound_pk)


def _hub_to(run: Any) -> EventHub:
    """A hub whose conversation turn route hands the message to `run`, as the communication manager's does."""
    hub = EventHub()
    hub.route(CONVERSATION_TURN, lambda event: run(event.carries["message"], inbound_pk=event.carries["inbound_pk"]))
    return hub

def _receive(workspace: SimpleNamespace, *msgs: UnifiedMessage) -> _Path:
    out = _Path(workspace.path)
    ctx = SimpleNamespace(workspace_path=workspace.path, running_work=RunningWork(), device_names=SimpleNamespace(resolve=lambda d: d))
    pipeline = InboundPipeline(ctx, _hub_to(out.run), out.emit)  # type: ignore[arg-type]

    async def receive_all() -> None:
        for msg in msgs:
            await pipeline.receive(msg.model_dump(mode="json"))

    asyncio.run(receive_all())
    return out


def _inbound_lines(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "INBOUND" and r.levelno == level]


def test_a_message_is_saved_before_its_tick(workspace: SimpleNamespace) -> None:
    out = _receive(workspace, _from_device(workspace.general.id))

    assert out.ticks == [(1, True)]  # the row was there when the tick went out (before: written only at the ingest)
    assert len(out.turns) == 1 and isinstance(out.turns[0], int)  # the turn is handed its row
    assert _agent(workspace.path, "msg-1")["status"] == "received"


def test_a_message_whose_save_fails_still_gets_its_tick_and_its_turn(workspace, caplog, monkeypatch) -> None:
    async def disk_full(_workspace_path: Path, _msg: UnifiedMessage) -> int:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(inbound_pipeline, "persist_inbound", disk_full)
    caplog.set_level(logging.DEBUG, logger="INBOUND")
    out = _receive(workspace, _from_device(workspace.general.id))

    assert out.ticks == [(0, True)] and out.turns == [None]  # the person is still answered
    errors = _inbound_lines(caplog, logging.ERROR)
    assert len(errors) == 1 and "Could not save the message" in errors[0]


# -- a busy database never loses a message, and a failed save is answered once (the lab run of December 10, 2026) ----


def _from_whatsapp(channel_id: int, *, msg_id: str = "wa-1") -> UnifiedMessage:
    routing = MessageRouting(id=msg_id, channel="whatsapp", direction="inbound", sender_id="lid-1",
                             metadata={"chat_channel_id": f"server-{channel_id}"})
    return UnifiedMessage(message_type=MESSAGE_TYPE_MESSAGE, routing=routing,
                          content=[ContentItem(content_type="text", body="hi")])


def _taken_in(workspace: SimpleNamespace, *msgs: UnifiedMessage) -> tuple[list[bool], list[dict[str, Any]],
                                                                         list[int | None]]:
    """What the pipeline answers for each message (taken in or not), each tick's data and each turn's row."""
    ticks: list[dict[str, Any]] = []
    turns: list[int | None] = []

    async def emit(tick: UnifiedMessage) -> None:
        assert tick.event is not None
        ticks.append(dict(tick.event.data))

    async def run(_msg: UnifiedMessage, *, inbound_pk: int | None) -> None:
        turns.append(inbound_pk)

    ctx = SimpleNamespace(workspace_path=workspace.path, running_work=RunningWork(), device_names=SimpleNamespace(resolve=lambda d: d))
    pipeline = InboundPipeline(ctx, _hub_to(run), emit)  # type: ignore[arg-type]

    async def receive_all() -> list[bool]:
        return [await pipeline.receive(msg.model_dump(mode="json")) for msg in msgs]

    return asyncio.run(receive_all()), ticks, turns


def _busy_database(*_args: Any, **_kwargs: Any) -> None:
    raise Busy("data.db's writers' turn didn't come in 30 s")


def _anyone_may_write(*_args: Any, **_kwargs: Any) -> None:
    """Admission, for a case about what comes after it: the message already names its conversation."""


def test_a_whatsapp_message_a_busy_database_kept_out_is_answered_not_kept_yet(workspace, caplog, monkeypatch) -> None:
    # Before: dropped with no tick, so WhatsApp held it until its next sign-in to the core
    monkeypatch.setattr(inbound_pipeline, "_admit", _busy_database)
    caplog.set_level(logging.DEBUG, logger="INBOUND")
    taken, ticks, turns = _taken_in(workspace, _from_whatsapp(workspace.general.id))

    assert taken == [False] and turns == [] and _kept(workspace.path, "wa-1") == 0
    assert ticks == [{EVENT_DATA_ANSWERING: False, EVENT_DATA_KEPT: False}]  # its channel hands it again
    warnings = _inbound_lines(caplog, logging.WARNING)
    assert len(warnings) == 1 and "database was busy past its wait" in warnings[0]
    assert "its channel hands it again" in warnings[0]
    assert _inbound_lines(caplog, logging.ERROR) == []


def test_a_phones_message_a_busy_database_kept_out_gets_no_tick(workspace, caplog, monkeypatch) -> None:
    # A phone takes any tick as delivered: with none it sends the message again by itself
    monkeypatch.setattr(inbound_pipeline, "_admit", _busy_database)
    caplog.set_level(logging.DEBUG, logger="INBOUND")
    taken, ticks, turns = _taken_in(workspace, _from_device(workspace.general.id))

    assert taken == [False] and ticks == [] and turns == []
    warnings = _inbound_lines(caplog, logging.WARNING)
    assert len(warnings) == 1 and "its sender sends it again" in warnings[0]


def test_a_message_kept_out_by_another_error_is_still_dropped_as_an_error(workspace, caplog, monkeypatch) -> None:
    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise sqlite3.OperationalError("no such table: users")  # nothing that passes by itself

    monkeypatch.setattr(inbound_pipeline, "_admit", broken)
    caplog.set_level(logging.DEBUG, logger="INBOUND")
    taken, ticks, turns = _taken_in(workspace, _from_whatsapp(workspace.general.id))

    assert taken == [False] and ticks == [] and turns == []
    errors = _inbound_lines(caplog, logging.ERROR)
    assert len(errors) == 1 and "Could not tell who wrote the message" in errors[0]


def test_a_whatsapp_message_whose_save_fails_is_answered_once(workspace, caplog, monkeypatch) -> None:
    # Before: its tick said "not kept" and its turn ran anyway; WhatsApp handed it again and a second turn ran
    saves: list[str] = []

    async def fails_the_first_time(workspace_path: Path, msg: UnifiedMessage) -> int:
        saves.append(msg.routing.id)
        if len(saves) == 1:
            raise sqlite3.OperationalError("database is locked")
        return await persist_inbound(workspace_path, msg)

    monkeypatch.setattr(inbound_pipeline, "_admit", _anyone_may_write)
    monkeypatch.setattr(inbound_pipeline, "persist_inbound", fails_the_first_time)
    caplog.set_level(logging.DEBUG, logger="INBOUND")
    message = _from_whatsapp(workspace.general.id)
    taken, ticks, turns = _taken_in(workspace, message, message)  # the second is the copy WhatsApp hands again

    assert taken == [False, True] and _kept(workspace.path, "wa-1") == 1
    assert [tick[EVENT_DATA_KEPT] for tick in ticks] == [False, True]
    assert len(turns) == 1 and isinstance(turns[0], int)  # one answer, for the copy that is kept
    errors = _inbound_lines(caplog, logging.ERROR)
    assert len(errors) == 1 and "Could not save the message — its channel hands it again" in errors[0]


def test_a_resent_message_is_kept_and_answered_once(workspace, caplog) -> None:
    # A device resends a message it isn't sure arrived, with the same id (before: a second paid turn, a second reply)
    caplog.set_level(logging.DEBUG, logger="INBOUND")
    first = _from_device(workspace.general.id, msg_id="msg-1")
    out = _receive(workspace, first, first)

    assert _kept(workspace.path, "msg-1") == 1
    assert len(out.ticks) == 2  # it gets its tick again: the sender wasn't sure it arrived
    assert len(out.turns) == 1 and isinstance(out.turns[0], int)  # and one answer
    again = [r for r in caplog.records if r.name == "INBOUND" and "already kept" in r.getMessage()]
    assert len(again) == 1 and again[0].levelno == logging.INFO


def test_the_tick_of_a_message_sent_too_long_ago_says_hiro_wont_answer(workspace) -> None:
    old = _from_device(workspace.general.id, sent=utc_now() - timedelta(hours=3))
    out = _receive(workspace, old)

    assert out.ticks == [(1, False)]  # kept all the same; WhatsApp leaves it unread


# -- the window ------------------------------------------------------------------------------------------------------


def test_within_window() -> None:
    now = utc_now()
    msg = _from_device(1, sent=now - timedelta(minutes=9))
    assert within_window(msg, 10, now)
    assert not within_window(msg, 9, now)


def test_notice_words_say_how_many_and_when() -> None:
    now = datetime(2026, 12, 3, 18, 0, tzinfo=datetime.now().astimezone().tzinfo)
    one = notice_words([now - timedelta(hours=2)], now)
    assert one.startswith("I missed your message from Today, 4:00 PM")
    several = notice_words([now - timedelta(hours=3), now - timedelta(hours=1, minutes=30)], now)
    assert several.startswith("I missed 2 messages you sent between Today, 3:00 PM and Today, 4:30 PM")
    assert "Send again what you still need." in several
    # A long outage of the channel: from when until when, instead of "while I was away"
    away = notice_words([now - timedelta(hours=2)], now, away="I was off WhatsApp from Yesterday until Today.")
    assert away == ("I was off WhatsApp from Yesterday until Today. I missed your message from Today, 4:00 PM. "
                    "Send it again if you still need it.")


# -- the agent: answered while young, else reported ------------------------------------------------------------------


class _Agent:
    """An agent manager whose turn only records that it ran, and the frames it sends."""

    def __init__(self, workspace: SimpleNamespace, *, ready: bool = True) -> None:
        self.sent: list[UnifiedMessage] = []
        self.ran: list[str] = []
        ctx = SimpleNamespace(workspace_path=workspace.path, preferences=None, stop_event=asyncio.Event(), running_work=RunningWork(),
                              device_names=SimpleNamespace(resolve=lambda d: d))
        self.manager = am.AgentManager(ctx, SimpleNamespace(graph_subscriber=None, enqueue_outbound=self._send))
        self.manager._graph = object()
        self.manager._handle_inner = self._turn  # type: ignore[method-assign]
        if ready:
            self.manager._ready.set()

    async def _send(self, msg: UnifiedMessage) -> None:
        self.sent.append(msg)

    async def _turn(self, msg: UnifiedMessage, **_: Any) -> None:
        self.ran.append(msg.routing.id)

    async def handle(self, msg: UnifiedMessage) -> None:
        await self.manager.handle(msg, inbound_pk=await persist_inbound(self.manager._ctx.workspace_path, msg))


async def _quiet(missed: MissedMessages) -> None:
    """Each conversation's notice job run, as the runner runs it once its misses have been quiet (Ground B phase 10:
    the job table holds the gathering, not a task in memory)."""
    from hirocli.domain import wake_ups
    from hirocli.runtime.scheduler import JobRun

    path = Path(missed._ctx.workspace_path)
    for job in wake_ups.of_part(path, missed_messages.PART):
        await missed.run_job(JobRun(path, job))
        wake_ups.remove(path, missed_messages.PART, job.purpose)


def test_old_messages_are_not_run_and_their_conversation_gets_one_notice(workspace, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger="AGENT.MISSED")
    agent = _Agent(workspace)
    held = utc_now() - timedelta(hours=3)

    async def scenario() -> None:
        # WhatsApp hands over what it held while the core was off, in a burst; then a new message
        await agent.handle(_from_device(workspace.general.id, msg_id="old-1", sent=held))
        await agent.handle(_from_device(workspace.general.id, msg_id="old-2", sent=held + timedelta(minutes=40)))
        await agent.handle(_from_device(workspace.general.id, msg_id="new-1"))
        await _quiet(agent.manager.missed)

    asyncio.run(scenario())

    assert agent.ran == ["new-1"]  # no paid turn for what is too old
    for msg_id in ("old-1", "old-2"):
        failed = _agent(workspace.path, msg_id)
        assert failed["status"] == "failed" and failed["error"]["code"] == "missed"
    notices = [m.content[0].body for m in agent.sent]
    assert len(notices) == 1 and notices[0].startswith("I missed 2 messages you sent between")
    assert _notices(workspace.path) == notices  # kept in the conversation's history too
    reported = [r for r in caplog.records if "Missed messages reported" in r.getMessage()]
    assert len(reported) == 1 and reported[0].levelno == logging.INFO


def test_a_message_sent_while_the_core_starts_waits_for_hiro_and_is_answered(workspace) -> None:
    agent = _Agent(workspace, ready=False)

    async def scenario() -> None:
        turn = asyncio.create_task(agent.handle(_from_device(workspace.general.id)))
        await asyncio.sleep(0.05)
        assert agent.ran == []  # Hiro isn't ready yet: the message waits, it isn't dropped
        agent.manager._ready.set()
        await turn

    asyncio.run(scenario())
    assert agent.ran == ["msg-1"] and agent.sent == []


def test_a_message_hiro_isnt_ready_for_within_its_window_is_reported(workspace, monkeypatch) -> None:
    agent = _Agent(workspace, ready=False)
    # Sent 10 minutes less a moment ago: its window ends before Hiro is ready
    msg = _from_device(workspace.general.id, sent=utc_now() - timedelta(minutes=10) + timedelta(seconds=0.1))

    async def scenario() -> None:
        await agent.handle(msg)
        await _quiet(agent.manager.missed)

    asyncio.run(scenario())
    assert agent.ran == []
    assert _agent(workspace.path, "msg-1")["error"]["code"] == "missed"
    assert len(agent.sent) == 1


# -- the start's sweep -----------------------------------------------------------------------------------------------


def test_the_start_reports_what_the_last_stop_left_unanswered(workspace) -> None:
    async def scenario() -> list[UnifiedMessage]:
        path = workspace.path
        received = await persist_inbound(path, _from_device(workspace.general.id, msg_id="waiting"))
        cut = await persist_inbound(path, _from_device(workspace.general.id, msg_id="cut-off"))
        await patch_message_metadata(path, cut, {"agent": {"status": "processing", "tools": ["x"]}})
        answered = await persist_inbound(path, _from_device(workspace.general.id, msg_id="answered"))
        await patch_message_metadata(path, answered, {"agent": {"status": "processing", "reply_id": "reply-1"}})
        done = await persist_inbound(path, _from_device(workspace.general.id, msg_id="done"))
        await patch_message_metadata(path, done, {"agent": {"status": "completed"}})
        assert received
        await asyncio.sleep(0.05)  # the Windows clock is coarse
        started = utc_now()  # the rows above came before this start
        await asyncio.sleep(0.05)
        await persist_inbound(path, _from_device(workspace.general.id, msg_id="after-start"))  # this start's own

        sent: list[UnifiedMessage] = []

        async def send(msg: UnifiedMessage) -> None:
            sent.append(msg)

        ctx = SimpleNamespace(workspace_path=path, device_names=SimpleNamespace(resolve=lambda d: d))
        missed = MissedMessages(ctx, send)  # type: ignore[arg-type]
        await missed.sweep(started)
        await _quiet(missed)
        return sent

    sent = asyncio.run(scenario())

    assert _agent(workspace.path, "waiting")["error"]["code"] == "missed"
    cut = _agent(workspace.path, "cut-off")
    assert cut["status"] == "failed" and cut["error"]["code"] == "interrupted" and cut["tools"] == ["x"]
    assert _agent(workspace.path, "answered")["status"] == "completed"  # its reply had gone out: not run again
    assert _agent(workspace.path, "done")["status"] == "completed"
    assert _agent(workspace.path, "after-start")["status"] == "received"  # this start's own message is left alone
    assert len(sent) == 1 and sent[0].content[0].body.startswith("I missed 2 messages")


def test_the_sweep_leaves_turns_older_than_its_lookback(workspace) -> None:
    async def scenario() -> list[UnifiedMessage]:
        await persist_inbound(workspace.path, _from_device(workspace.general.id, msg_id="long-ago"))
        sent: list[UnifiedMessage] = []

        async def send(msg: UnifiedMessage) -> None:
            sent.append(msg)

        ctx = SimpleNamespace(workspace_path=workspace.path, running_work=RunningWork(), device_names=SimpleNamespace(resolve=lambda d: d))
        later = utc_now() + missed_messages.SWEEP_LOOKBACK + timedelta(hours=1)
        missed = MissedMessages(ctx, send)  # type: ignore[arg-type]
        await missed.sweep(later)
        await _quiet(missed)
        return sent

    assert asyncio.run(scenario()) == []
    assert _agent(workspace.path, "long-ago")["status"] == "received"


@pytest.mark.asyncio
async def test_a_message_hiro_told_it_cant_answer_is_not_reported_as_missed_later(tmp_path, monkeypatch) -> None:
    # No chat model: Hiro says so at once; its row says the turn never ran, so the next start's sweep leaves it
    from hiro_memory.testing import ScriptedChatModel

    from hirocli.runtime.tests.test_turn_limits import _build, _manager

    compiled, _, graph = _build(tmp_path, ScriptedChatModel(responses=[]), tools=())
    mgr, _ = _manager(tmp_path, monkeypatch, compiled, graph, time_limit_s=30)
    monkeypatch.setattr("hirocli.domain.preferences.resolve_character_llm", lambda *a, **k: None)
    general = _list_channels(tmp_path)[0]
    msg = _from_device(general.id)
    pk = await persist_inbound(tmp_path, msg)

    await mgr._handle_inner(msg, inbound_pk=pk)

    agent = _agent(tmp_path, "msg-1")
    assert agent["status"] == "failed" and agent["error"]["code"] == "no_chat_model"
    sent: list[UnifiedMessage] = []

    async def send(m: UnifiedMessage) -> None:
        sent.append(m)

    ctx = SimpleNamespace(workspace_path=tmp_path, device_names=SimpleNamespace(resolve=lambda d: d))
    missed = MissedMessages(ctx, send)  # type: ignore[arg-type]
    await missed.sweep(utc_now() + timedelta(seconds=1))
    await _quiet(missed)
    assert sent == []


def test_a_burst_of_misses_is_one_notice_job_that_a_stop_keeps(workspace) -> None:
    # Ground B phase 10: the gathering is a job, due a few seconds after the last miss; a stop before it went kept
    # nothing before (a task in memory), now the next start sends it, by its own id, never twice
    from hirocli.domain import wake_ups

    agent = _Agent(workspace)
    held = utc_now() - timedelta(hours=3)

    async def scenario() -> None:
        for i in range(3):
            await agent.handle(_from_device(workspace.general.id, msg_id=f"old-{i}", sent=held + timedelta(minutes=i)))

    asyncio.run(scenario())
    [job] = wake_ups.of_part(workspace.path, missed_messages.PART)
    assert len(job.data["sent"]) == 3 and job.at > utc_now()  # one notice, after the burst is quiet
    assert agent.sent == []  # nothing went before its time

    again = _Agent(workspace)  # the next start's core

    async def start() -> None:
        from hirocli.runtime.scheduler import JobRun

        run = JobRun(workspace.path, job)
        await again.manager.missed.run_job(run)
        await again.manager.missed.run_job(run)  # tried again after a failure: not said twice

    asyncio.run(start())
    assert len(again.sent) == 1 and again.sent[0].content[0].body.startswith("I missed 3 messages")
