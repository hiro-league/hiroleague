"""The stress suite, the message side (Ground B, phase 6; the design's §10, "The stress suite").

The core's real extension socket on a free port, its real chat path (the inbound pipeline, the event hub, the send
lines) on a temporary workspace's real files, and the echo channel plugin started by the core as a real process, made
slow, unable to send, refusing, hanging, stopped or killed by its switches. Hiro is a stand-in that answers each
message in its conversation's line, as the agent does, and saves its reply waiting, as the reply writer does: no AI,
no real WhatsApp. What differs between Windows, Linux and Mac (processes, sockets, SQLite's locks, the clock) is what
it tries, so the lab runs it on every system: ``./scripts/run-tests.sh hirocli/src/hirocli/runtime/tests -m stress``.
The commit's check leaves it out (hirocli/conftest.py).

It passes when no message is lost, none is answered twice, one slow conversation never holds up another, and
everything ends with an answer, a reason or a notice; and the core's loop never stalls (each case watches it).
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import ExitStack
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk.base import ChannelPlugin
from hiro_channel_sdk.constants import ENV_PAIRING_CODE
from hiro_channel_sdk.models import ChannelInfo, UnifiedMessage
from hiro_channel_sdk.runner import PluginRunner
from hiro_commons.one_at_a_time import OneAtATime
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_now

from hirocli.domain import data_store, reply_delivery
from hirocli.domain.access import CORE_SOURCE, set_rights
from hirocli.domain.channel_config import ChannelConfig, save_channel_config
from hirocli.domain.config import Config
from hirocli.domain.conversation_channel import resolve_chat_channel_from_metadata
from hirocli.domain.data_store import data_db_path, get_default_user_id
from hirocli.domain.db import db_path, kept_open
from hirocli.domain.message_store import COMPLETED, patch_message_metadata, save_message
from hirocli.domain.people import add_person
from hirocli.domain.preferences import load_preferences
from hirocli.domain.said import MISSED_NOTICE, SAID_KEY
from hirocli.runtime import extension_manager as extension_manager_module
from hirocli.runtime import part_health as part_health_module
from hirocli.runtime.channel_links import ChannelLinks
from hirocli.runtime.communication_manager import CommunicationManager
from hirocli.runtime.device_targeting import DeviceTargeting
from hirocli.runtime.extension_manager import ExtensionManager
from hirocli.runtime.loop_sentinel import run_loop_stall_sentinel
from hirocli.runtime.graph_event_subscriber import _build_reply_envelope
from hirocli.domain.events import get_domain_event_bus
from hirocli.runtime import missed_messages, outbox
from hirocli.runtime.missed_messages import MissedMessages
from hirocli.runtime.outbox import Outbox
from hirocli.runtime.scheduler import NEVER, Scheduler
from hirocli.runtime.part_health import PartHealth
from hirocli.runtime.request_handler import RequestHandler
from hirocli.runtime.state_file import StateFile

pytestmark = pytest.mark.stress

OWNER_NUMBER = "201000000000"
LOOP_STALL_S = 1.0  # the most the core's loop may go without a turn, on the slowest lab machine


def _number(n: int) -> str:
    return f"2010000001{n:02d}"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def _wait_for(what: str, predicate: Callable[[], bool], timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"not reached in {timeout:.0f} s: {what}")
        await asyncio.sleep(0.05)


async def _wait_for_rows(what: str, predicate: Callable[[], bool], timeout: float = 30.0) -> None:
    """``_wait_for`` for a condition that reads the database: read in a thread, as the core reads it. On the lab's
    Windows 10 (December 10, 2026) such a read, on the loop, waited 6 s on data.db, and a case whose checks had all
    passed failed on "the core's loop stalled 5.97 s", a stall of the suite's own."""
    deadline = time.monotonic() + timeout
    while not await asyncio.to_thread(predicate):
        if time.monotonic() > deadline:
            raise AssertionError(f"not reached in {timeout:.0f} s: {what}")
        await asyncio.sleep(0.05)


class _Hiro:
    """Hiro's stand-in: one turn at a time per conversation, in arrival order, as the agent's turn line does; each
    reply saved waiting on its channel, as the reply writer does, then queued on the send line."""

    def __init__(self, workspace: Path, comm: CommunicationManager) -> None:
        self._workspace = workspace
        self._comm = comm
        self._turns = OneAtATime()
        self.slow: dict[str, float] = {}  # a sender's turn takes this long
        self.answered: list[str] = []

    async def handle(self, msg: UnifiedMessage, *, inbound_pk: int | None) -> None:
        # Off the loop, as the agent reads a turn's conversation: on the lab's Windows 11 this read, on the loop,
        # waited on data.db and the case failed with "the core's loop stalled 5.53 s", a stall of the stand-in's own
        conversation = await asyncio.to_thread(resolve_chat_channel_from_metadata, self._workspace,
                                               msg.routing.metadata)
        async with self._turns.hold(conversation.id):
            await asyncio.sleep(self.slow.get(msg.routing.sender_id, 0.0))
            reply_id = f"reply-{msg.routing.id}"
            body = f"re: {msg.content[0].metadata.get('description') or msg.content[0].body}"
            until = utc_now() + timedelta(minutes=10)  # its answer window, as the one way to speak gives it
            await save_message(self._workspace, external_id=reply_id, channel_id=int(conversation.id),
                               sender_type="agent", sender_id="server", content_type="text", body=body,
                               metadata={"in_reply_to": msg.routing.id,
                                         **reply_delivery.waiting(msg.routing.channel, until=until)})
            self.answered.append(msg.routing.id)
            if inbound_pk is not None:  # the turn's end, as the agent writes it
                await patch_message_metadata(self._workspace, inbound_pk, {"agent": {"status": COMPLETED}})
            await self._comm.enqueue_outbound(_build_reply_envelope(msg, body, reply_id))


class _Core:
    """The core's message side on a workspace, with the echo channel it starts as a process."""

    def __init__(self, workspace: Path, *, echo: dict[str, Any] | None = None, port: int | None = None) -> None:
        self.workspace = workspace
        self.port = port or _free_port()
        self.notices: list[tuple[str, str]] = []
        save_channel_config(workspace, ChannelConfig(name="echo", enabled=True, config=echo or {"mode": "record"}))
        prefs = load_preferences(workspace)
        prefs.channels.restart_first_s = 1
        prefs.channels.restart_longest_s = 1
        prefs.channels.restarts_before_giving_up = 2
        prefs.channels.send_time_limit_s = 2
        self.ctx = SimpleNamespace(
            workspace_path=workspace, workspace_name="stress",
            config=Config(extension_host="127.0.0.1", extension_port=self.port, log_level="INFO"),
            stop_event=asyncio.Event(), device_names=SimpleNamespace(resolve=lambda device_id: device_id),
            log_dir=workspace / "logs", part_health=(health := PartHealth(workspace)),
            channel_links=ChannelLinks(workspace, StateFile(workspace), health),
            preferences=SimpleNamespace(current=prefs), device_targeting=DeviceTargeting(workspace),
        )
        self.ctx.part_health.on_turn(self._told)
        self.manager = ExtensionManager(self.ctx, RequestHandler(self.ctx))  # type: ignore[arg-type]
        self.comm = CommunicationManager(self.ctx, sink=self.manager)  # type: ignore[arg-type]
        self.manager.set_chat_handler(self.comm.receive)
        # The send lines and the outbox, as the core wires them (Ground B phase 10)
        self.ctx.send_lines = self.comm.send_lines
        self.ctx.outbox = self.outbox = Outbox(workspace, self.comm.send_lines)
        self.manager.on_channel_ready(self.outbox.signed_in)
        self.hiro = _Hiro(workspace, self.comm)
        self.comm.attach_agent_manager(self.hiro)  # type: ignore[arg-type]
        # The runner, with the parts whose jobs the message side sets (Ground B phase 10): the missed-messages notice
        # and the outbox
        self.missed = MissedMessages(self.ctx, self.comm.enqueue_outbound)  # type: ignore[arg-type]
        self.scheduler = Scheduler(workspace, self.ctx.stop_event)
        self.scheduler.register(missed_messages.PART, self.missed.run_job, label="Missed messages", allowed=5)
        self.scheduler.register(outbox.PART, self.outbox.run_job, label="Outbox", ending=NEVER)
        self._running: list[asyncio.Task[Any]] = []
        self._databases = ExitStack()
        self.longest_stall = 0.0

    def _told(self, name: str, state: str, *_: Any, **__: Any) -> None:
        self.notices.append((name, state))

    async def start(self) -> None:
        get_domain_event_bus().attach_loop(asyncio.get_running_loop())  # the job table's changes wake the runner
        # One connection to each database stays open while the core runs, as the server keeps them (db.kept_open)
        await asyncio.to_thread(self._databases.enter_context,
                                kept_open(db_path(self.workspace), data_db_path(self.workspace)))
        await outbox.settle_at_start(self.workspace)  # before any send line opens, as the core does
        self._running = [asyncio.create_task(self.manager.run()), asyncio.create_task(self.comm.serve()),
                         asyncio.create_task(self._watch_loop()), asyncio.create_task(self.scheduler.run()),
                         # The core's own sentinel, at the suite's limit: a stall's line in the case's log names
                         # where the loop was held (the lab's "stalled 5.53 s" named no place)
                         asyncio.create_task(run_loop_stall_sentinel(warn_s=LOOP_STALL_S / 2, every_s=0.1,
                                                                     sample_s=0.1))]
        await self.echo_up()

    async def echo_up(self) -> None:
        await _wait_for("the echo channel is connected", lambda: "echo" in self.manager.get_connected_channels())
        # The core's settings reach the plugin after it connects; a mode a case sets before them was put back to the
        # settings' mode (the lab caught "each reply waits" failing that way), so wait for them first
        deadline = time.monotonic() + 30
        while not (await self.call("echo.received")).get("configured"):
            if time.monotonic() > deadline:
                raise AssertionError("not reached in 30 s: the echo channel has the core's settings")
            await asyncio.sleep(0.05)

    async def stop(self) -> None:
        """A clean stop: the core stops its plugins."""
        self.ctx.stop_event.set()
        await asyncio.wait_for(self._running[0], 30)
        for task in self._running[1:]:
            task.cancel()
        await asyncio.to_thread(self._databases.close)

    def kill(self) -> None:
        """The core ends at once, mid-work: its tasks end and nothing is stopped in order; its plugin is left running
        (the next start ends it, as a leftover)."""
        for task in self._running:
            task.cancel()
        self._databases.close()

    async def _watch_loop(self) -> None:
        """The longest the loop went without a turn: a stall a blocking save on the loop would cause."""
        while True:
            before = time.monotonic()
            await asyncio.sleep(0.05)
            self.longest_stall = max(self.longest_stall, time.monotonic() - before - 0.05)

    async def call(self, name: str, **params: Any) -> dict[str, Any]:
        return await self.manager.call_channel("echo", name, params, timeout=15)

    async def say(self, person: int, count: int, *, prefix: str = "", voice: bool = False, start: int = 0) -> None:
        await self.call("echo.say", sender=f"person-{person}", id_prefix=prefix or f"p{person}", count=count,
                        voice=voice, start=start, metadata={"sender_number": _number(person)})

    def rows(self, sql: str, *args: Any) -> list[tuple[Any, ...]]:
        """Blocking: a case reads through it in a thread (``_wait_for_rows``, ``asyncio.to_thread``), never on the
        loop."""
        with opened(data_db_path(self.workspace)) as conn:
            return conn.execute(sql, args).fetchall()

    def kept(self, prefix: str) -> list[str]:
        """The messages kept whose id starts with ``prefix``, in the order kept."""
        return [r[0] for r in self.rows("SELECT external_id FROM messages WHERE sender_type = 'user' "
                                        "AND external_id LIKE ? ORDER BY id", f"{prefix}%")]

    def states(self) -> dict[str, str]:
        """Each reply's delivery state (its one place's), by the message it answers."""
        return {r[0]: r[1] for r in self.rows(
            "SELECT json_extract(m.metadata, '$.in_reply_to'), json_extract(p.value, '$.state') FROM messages m, "
            "json_each(m.metadata, '$.places') p WHERE m.sender_type = 'agent'")}

    def assert_no_stall(self) -> None:
        assert self.longest_stall < LOOP_STALL_S, f"the core's loop stalled {self.longest_stall:.2f} s"


@pytest.fixture(autouse=True)
def _echo_found(monkeypatch: pytest.MonkeyPatch) -> None:
    """The echo channel's command is found however pytest started: the scripts folder of the Python running the suite
    goes first on PATH. The lab starts pytest with the environment's Python, not activated, and every case failed with
    the echo channel's command not found."""
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""))


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The owner and five people who may talk to Hiro, each with a WhatsApp number (the echo channel finds them by
    it); each reply the echo channel takes is written to a file the suite counts, across its restarts."""
    get_default_user_id(tmp_path)
    add_person(tmp_path, name="Owner", role_id="owner", whatsapp=OWNER_NUMBER)
    set_rights(tmp_path, "adult", CORE_SOURCE, ["assistant.talk"])
    for n in range(1, 6):
        add_person(tmp_path, name=f"Person {n}", role_id="adult", whatsapp=_number(n))
    monkeypatch.setenv("HIRO_ECHO_TAKEN_FILE", str(tmp_path / "taken.txt"))
    return tmp_path


def _taken(workspace: Path) -> list[str]:
    path = workspace / "taken.txt"
    return path.read_text(encoding="utf-8").split() if path.exists() else []


# -- many senders, one slow ------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_many_senders_at_once_each_in_order_and_a_slow_one_holds_up_no_other(workspace: Path) -> None:
    core = _Core(workspace)
    await core.start()
    try:
        core.hiro.slow["person-1"] = 0.5  # one conversation's turns are slow
        await asyncio.gather(*(core.say(n, 10, voice=n in (2, 3)) for n in range(1, 6)))
        others = [f"p{n}-{i}" for n in range(2, 6) for i in range(10)]
        await _wait_for("the other conversations are answered", lambda: set(others) <= set(_taken_ids(workspace)))
        assert len([m for m in core.hiro.answered if m.startswith("p1-")]) < 10  # the slow one still answering
        await _wait_for("every message is answered", lambda: len(_taken(workspace)) == 50, timeout=60)

        assert len(_taken(workspace)) == len(set(_taken(workspace))) == 50  # each reply once
        for n in range(1, 6):
            kept = await asyncio.to_thread(core.kept, f"p{n}-")
            assert kept == [f"p{n}-{i}" for i in range(10)]  # each kept once, in order
            replies = [t for t in _taken_ids(workspace) if t.startswith(f"p{n}-")]
            assert replies == [f"p{n}-{i}" for i in range(10)]  # answered in order
        assert set((await asyncio.to_thread(core.states)).values()) == {reply_delivery.SENT}
        core.assert_no_stall()
    finally:
        await core.stop()


def _taken_ids(workspace: Path) -> list[str]:
    """The messages whose replies the channel took, in the order taken."""
    return [t.removeprefix("reply-") for t in _taken(workspace)]


# -- a busy database --------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_writer_holding_the_database_delays_saves_and_never_the_loop(workspace: Path) -> None:
    core = _Core(workspace)
    await core.start()
    try:
        held = asyncio.Event()

        def hold_the_database() -> None:
            with sqlite3.connect(str(data_db_path(workspace)), isolation_level=None) as conn:
                conn.execute("BEGIN EXCLUSIVE")
                held.set()
                time.sleep(3)
                conn.execute("COMMIT")

        holder = asyncio.create_task(asyncio.to_thread(hold_the_database))
        await _wait_for("the database is held", held.is_set)
        await asyncio.gather(core.say(1, 3), core.say(2, 3))
        await holder
        await _wait_for("every message is answered", lambda: len(_taken(workspace)) == 6)
        assert sorted(_taken_ids(workspace)) == sorted(f"p{n}-{i}" for n in (1, 2) for i in range(3))
        core.assert_no_stall()
    finally:
        await core.stop()


@pytest.mark.asyncio
async def test_a_writer_holding_the_database_past_the_wait_loses_no_message(workspace: Path) -> None:
    core = _Core(workspace)
    await core.start()
    try:
        held = asyncio.Event()

        def hold_the_database() -> None:
            with sqlite3.connect(str(data_db_path(workspace)), isolation_level=None) as conn:
                conn.execute("BEGIN EXCLUSIVE")
                held.set()
                # Past Python's 5 s busy wait, which a person's first message waited at admission before it was
                # dropped (the lab's Windows 11, December 10, 2026): its write now takes its turn and waits longer
                time.sleep(7)
                conn.execute("COMMIT")

        holder = asyncio.create_task(asyncio.to_thread(hold_the_database))
        await _wait_for("the database is held", held.is_set)
        await asyncio.gather(core.say(1, 3), core.say(2, 3))
        await holder
        await _wait_for("every message is answered", lambda: len(_taken(workspace)) == 6)
        assert sorted(_taken_ids(workspace)) == sorted(f"p{n}-{i}" for n in (1, 2) for i in range(3))
        core.assert_no_stall()
    finally:
        await core.stop()


@pytest.mark.asyncio
async def test_a_message_a_held_database_keeps_out_comes_again_and_is_answered_once(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The wait shortened so that the hold outlasts it: admission can't make each person's chat user, answers "not kept
    # yet", and the channel hands the message again until it is kept. Before, it was dropped with no tick.
    monkeypatch.setattr(data_store, "WRITE_WAIT_S", 1.0)
    core = _Core(workspace)
    await core.start()
    try:
        held = asyncio.Event()

        def hold_the_database() -> None:
            with sqlite3.connect(str(data_db_path(workspace)), isolation_level=None) as conn:
                conn.execute("BEGIN EXCLUSIVE")
                held.set()
                time.sleep(4)
                conn.execute("COMMIT")

        holder = asyncio.create_task(asyncio.to_thread(hold_the_database))
        await _wait_for("the database is held", held.is_set)
        await asyncio.gather(core.say(1, 3), core.say(2, 3))
        await holder
        await _wait_for("every message is answered", lambda: len(set(_taken(workspace))) == 6)
        await asyncio.sleep(1)  # a second answer to a message handed again would arrive now
        ids = sorted(f"p{n}-{i}" for n in (1, 2) for i in range(3))
        assert sorted(_taken_ids(workspace)) == ids and sorted(await asyncio.to_thread(core.kept, "p")) == ids
        core.assert_no_stall()
    finally:
        await core.stop()


# -- the channel goes away, can't send, refuses, hangs ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_channel_stops_while_replies_go_and_each_arrives_once_after_it_signs_in(workspace: Path) -> None:
    core = _Core(workspace)
    await core.start()
    try:
        core.hiro.slow["person-1"] = 0.2
        await core.say(1, 12)
        await _wait_for("a few replies went", lambda: len(_taken(workspace)) >= 3)
        await core.call("echo.stop")  # it ends at once, as a crash does; the core starts it again
        await _wait_for("every reply arrived", lambda: len(set(_taken(workspace))) == 12, timeout=60)
        await asyncio.sleep(1)
        assert sorted(_taken_ids(workspace)) == sorted(f"p1-{i}" for i in range(12))  # none twice
        assert set((await asyncio.to_thread(core.states)).values()) == {reply_delivery.SENT}
        core.assert_no_stall()
    finally:
        await core.stop()


@pytest.mark.asyncio
async def test_a_channel_that_cant_send_marks_nothing_sent_and_each_goes_once_it_can(workspace: Path) -> None:
    core = _Core(workspace)
    await core.start()
    try:
        await core.call("echo.mode", mode="not_sent")
        await core.say(1, 5)
        await _wait_for_rows("each reply waits",
                             lambda: list(core.states().values()).count(reply_delivery.WAITING) == 5)
        assert _taken(workspace) == []
        await core.call("echo.stop")  # signs in again in its settings' mode (record): what waits goes
        await _wait_for("each reply went", lambda: len(_taken(workspace)) == 5, timeout=60)
        assert sorted(_taken_ids(workspace)) == sorted(f"p1-{i}" for i in range(5))
        # The channel takes a reply before its answer reaches the core, so the last one may still be handed over
        # here: the lab caught it on Ubuntu
        await _wait_for_rows("each reply is marked sent", lambda: set(core.states().values()) == {reply_delivery.SENT})
    finally:
        await core.stop()


@pytest.mark.asyncio
async def test_a_reply_refused_for_good_is_never_handed_over_again(workspace: Path) -> None:
    core = _Core(workspace, echo={"mode": "refuse"})
    await core.start()
    try:
        await core.say(1, 3)
        await _wait_for_rows("each reply is refused",
                             lambda: list(core.states().values()).count(reply_delivery.REFUSED) == 3)
        await core.call("echo.stop")
        await core.echo_up()
        await core.call("echo.mode", mode="record")
        await asyncio.sleep(2)
        states = await asyncio.to_thread(core.states)
        assert _taken(workspace) == [] and set(states.values()) == {reply_delivery.REFUSED}
    finally:
        await core.stop()


class _Other(ChannelPlugin):
    """A second channel, in this process: takes every reply."""

    def __init__(self) -> None:
        self.taken: list[str] = []

    @property
    def info(self) -> ChannelInfo:
        return ChannelInfo(name="other", version="1", description="the stress suite's second channel")

    async def on_configure(self, config: dict[str, Any]) -> None: ...

    async def on_start(self) -> None: ...

    async def on_stop(self) -> None: ...

    async def send(self, message: UnifiedMessage) -> None:
        if message.message_type == "message":
            self.taken.append(message.routing.id)


@pytest.mark.asyncio
async def test_a_channel_hanging_on_a_hand_over_holds_only_its_own_send_line(workspace: Path) -> None:
    save_channel_config(workspace, ChannelConfig(name="other", enabled=False))
    core = _Core(workspace, echo={"mode": "hang"})
    await core.start()
    other = _Other()
    runner = PluginRunner(other, f"ws://127.0.0.1:{core.port}", workspace / "other-keys",
                          pairing_code=core.manager._new_start_code("other"))
    running = asyncio.create_task(runner.run())
    try:
        await _wait_for("the other channel is connected", lambda: "other" in core.manager.get_connected_channels())
        await core.say(1, 1)
        await asyncio.sleep(0.5)
        await other.emit(UnifiedMessage.model_validate({
            "routing": {"id": "o-1", "channel": "other", "direction": "inbound", "sender_id": "x",
                        "metadata": {"sender_number": _number(2)}},
            "content": [{"content_type": "text", "body": "hi"}]}))
        await _wait_for("the other channel's reply went", lambda: other.taken == ["reply-o-1"], timeout=5)
        assert (await asyncio.to_thread(core.states))["p1-0"] == reply_delivery.HANDED_OVER  # echo's hand-over hangs
        await _wait_for_rows("echo's reply is unsure", lambda: core.states()["p1-0"] == reply_delivery.UNSURE,
                             timeout=10)
        core.assert_no_stall()
    finally:
        runner.stop()
        await asyncio.wait_for(running, 10)
        await core.stop()


# -- floods and lanes --------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_one_sender_flooding_holds_up_no_other_and_every_message_is_kept_once(workspace: Path) -> None:
    core = _Core(workspace)
    await core.start()
    try:
        core.hiro.slow["person-1"] = 0.01
        flood = asyncio.create_task(core.say(1, 100, prefix="flood"))
        await asyncio.gather(core.say(2, 3), core.say(3, 3))
        others = [f"p{n}-{i}" for n in (2, 3) for i in range(3)]
        await _wait_for("the two others are answered", lambda: set(others) <= set(_taken_ids(workspace)), timeout=10)
        await flood
        await _wait_for("every flood message is answered",
                        lambda: len([t for t in _taken_ids(workspace) if t.startswith("flood")]) == 100, timeout=90)
        kept = await asyncio.to_thread(core.kept, "flood-")
        assert sorted(kept) == sorted(f"flood-{i}" for i in range(100)) and len(kept) == 100  # each once
        assert len(_taken(workspace)) == len(set(_taken(workspace)))
        core.assert_no_stall()
    finally:
        await core.stop()


# -- parts that stop ---------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_plugin_killed_past_its_restarts_comes_back_and_the_owner_is_told_once_each_way(
        workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extension_manager_module, "BACK_AFTER_S", 2)
    monkeypatch.setattr(extension_manager_module, "_WATCH_EVERY_S", 0.2)
    monkeypatch.setattr(part_health_module, "BACK_AFTER_S", 2)
    core = _Core(workspace)
    await core.start()
    try:
        for _ in range(4):  # past the two restarts allowed
            proc = core.manager._starter.current("echo")
            assert proc is not None
            proc.kill()
            await _wait_for("it is started again", lambda p=proc: core.manager._starter.current("echo") not in (None, p),
                            timeout=20)
            await core.echo_up()
        await _wait_for("the owner is told it is back", lambda: ("echo", part_health_module.CAME_BACK) in core.notices,
                        timeout=30)
        assert core.notices.count(("echo", part_health_module.WENT_DOWN)) == 1
        assert core.notices.count(("echo", part_health_module.CAME_BACK)) == 1
        await core.say(1, 1)  # and it works
        await _wait_for("its reply went", lambda: _taken(workspace) == ["reply-p1-0"])
    finally:
        await core.stop()


@pytest.mark.asyncio
async def test_a_process_record_whose_number_another_process_took_is_left_alone(workspace: Path) -> None:
    # A power cut: the record names a number now taken by another process (an old record has no start time)
    other = _sleeper()
    try:
        record = workspace / "run" / "channel-echo.pid"
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(f"{other.pid}\n", encoding="utf-8")
        core = _Core(workspace)
        await core.start()
        await core.stop()
        assert other.poll() is None  # still running
    finally:
        other.kill()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a plugin with its core already: the process job")
def test_a_plugin_ends_when_the_core_that_started_it_ends(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A crashed core, or a foreground start's closed terminal, left the plugin running on Mac and Linux
    # The plugin is given a pairing code and a socket that takes its connection and never answers, so it stays up trying
    # to sign in: with neither, it ended by itself at once ("no pairing code left"), and the case failed on Linux and
    # passed on a Mac only while the plugin was still starting at its fixed 1 s look
    core_stand_in = _sleeper()
    monkeypatch.setenv("HIRO_CORE_PID", str(core_stand_in.pid))
    monkeypatch.setenv(ENV_PAIRING_CODE, "000000")
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(30)
        plugin = subprocess.Popen(["hiro-channel-echo", "--hiro-ws",  # noqa: S607
                                   f"ws://127.0.0.1:{listener.getsockname()[1]}", "--key-dir",
                                   str(workspace / "echo-keys"), "--log-dir", str(workspace / "logs")])
        try:
            connection, _ = listener.accept()  # it is up and signing in
            with connection:
                assert plugin.poll() is None
                core_stand_in.kill()
                core_stand_in.wait()
                plugin.wait(timeout=30)  # it ends within its check of the core (raises if it outlived it)
            ended_with_core = [p for p in (workspace / "logs").glob("channel-echo-*")
                               if "the core that started it has ended" in p.read_text(encoding="utf-8")]
            assert ended_with_core, "the plugin ended for another reason than its core's end"
        finally:
            plugin.kill()
            core_stand_in.kill()


def _sleeper() -> subprocess.Popen[bytes]:
    """Another process, doing nothing for a while."""
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])  # noqa: S603


# -- the core killed in the middle -------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_core_killed_mid_work_leaves_every_message_an_answer_or_a_notice(workspace: Path) -> None:
    core = _Core(workspace)
    await core.start()
    await core.call("echo.mode", mode="not_sent")
    core.hiro.slow["person-2"] = 30  # person 2's turn is cut off by the kill
    await core.say(1, 3)
    await core.say(2, 2)
    # Each reply is saved as waiting before its hand-over, so the count alone could be reached while the last was still
    # with the channel: the kill then left it handed over, which is never sent again (Windows 11 in the lab). Wait for
    # the channel's three "not sent" answers too
    await _wait_for_rows("person 1's replies wait",
                         lambda: list(core.states().values()).count(reply_delivery.WAITING) == 3)
    await _wait_for_not_sent(core, 3)
    await _wait_for_rows("person 1's replies wait",
                         lambda: list(core.states().values()).count(reply_delivery.WAITING) == 3)
    await _wait_for_rows("person 2's messages are kept", lambda: len(core.kept("p2-")) == 2)
    core.kill()
    port = core.port
    await asyncio.sleep(0.5)

    again = _Core(workspace, port=port)  # the next start: its settings' mode (record) again
    await again.start()
    try:
        await again.missed.sweep(utc_now() + timedelta(seconds=1))
        await _wait_for("person 1's waiting replies went", lambda: {f"reply-p1-{i}" for i in range(3)} <= set(
            _taken(workspace)), timeout=30)
        await _wait_for_rows("every message has an answer or a notice", lambda: all(
            _answered_or_noticed(again, m) for m in again.kept("p")), timeout=30)
        await _wait_for_rows("person 2's notice went", lambda: (notices := _notices(again)) and set(notices) <= set(
            _taken(workspace)), timeout=30)
        # One notice for person 2's conversation; person 1 was answered
        assert len(await asyncio.to_thread(_notices, again)) == 1
        assert len(_taken(workspace)) == len(set(_taken(workspace)))
    finally:
        await again.stop()


async def _wait_for_not_sent(core: _Core, count: int, timeout: float = 30.0) -> None:
    """Until the echo channel has answered ``count`` replies "can't send now"."""
    deadline = time.monotonic() + timeout
    while int((await core.call("echo.received")).get("not_sent", 0)) < count:
        if time.monotonic() > deadline:
            raise AssertionError(f"not reached in {timeout:.0f} s: the channel answered {count} replies 'not sent'")
        await asyncio.sleep(0.05)


def _notices(core: _Core) -> list[str]:
    # The notice's mark is the one mark of what Hiro says (Ground B, phase 8): the old $.notice mark is moved into it at
    # start, so a query for it found nothing and the case failed on every system
    return [n for (n,) in core.rows("SELECT external_id FROM messages WHERE json_extract(metadata, ?) = ?",
                                    f"$.{SAID_KEY}.kind", MISSED_NOTICE.name)]


def _answered_or_noticed(core: _Core, msg_id: str) -> bool:
    """A reply answers it, or its row says it was reported missed."""
    if core.rows("SELECT 1 FROM messages WHERE json_extract(metadata, '$.in_reply_to') = ?", msg_id):
        return True
    [(raw,)] = core.rows("SELECT metadata FROM messages WHERE external_id = ?", msg_id)
    return json.loads(raw).get("agent", {}).get("status") in ("failed", "missed")
