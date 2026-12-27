"""The owner is told when a part goes down and when it is back (Ground B, phase 6).

- A part's state is one event of the hub: it passes the gate as the house's own notice, even in quiet hours.
- Delivery sends it to the owner's WhatsApp whatever their reminders choice, never marked as started by Hiro, and no
  chat lists it (Michel, Dec 25, 2026); in quiet hours it waits for them to end (Michel, Dec 7, 2026): its WhatsApp
  place's earliest time, which the outbox keeps across a restart (Ground B, phase 10); a part back before the end
  withdraws its waiting copy.
- Each notice is the story ``core.part_state``, titled with the part and its state.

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
from hiro_commons import switchboard
from hiro_commons.logging_foundation.line import ATTRIBUTES
from hiro_commons.timestamps import human_datetime, utc_now

from hirocli.domain import message_store, reply_delivery, wake_ups
from hirocli.domain.data_store import data_db_path, ensure_data_db, get_default_user_id
from hirocli.domain.db import ensure_db
from hirocli.domain.events import DomainEvent, DomainEventType
from hirocli.domain.preferences.models_limits import LimitsPreferences
from hirocli.runtime import speak as speak_module
from hirocli.runtime.extension_manager import ChannelCallError
from hirocli.runtime import outbound_pipeline, outbox, part_notices, permission_gate
from hirocli.runtime.delivery import Delivery
from hirocli.runtime.event_hub import DELIVERY, NOT_SENT, SENT, EventHub
from hirocli.runtime.part_notices import PartNotices, notice_title
from hirocli.runtime.permission_gate import PermissionGate
from hirocli.runtime.scheduler import JobRun
from hirocli.services.ai_ask.limit_warning import LimitWarning
from hirocli.runtime.tests.send_lines import Channels, with_send_lines

pytestmark = pytest.mark.asyncio

OPEN = LimitsPreferences(quiet_from="00:00", quiet_to="00:00", gap_hours=0, most_per_day=0, most_unanswered=0,
                         most_spent=0)


def _quiet_now() -> LimitsPreferences:
    now = utc_now()
    return OPEN.model_copy(update={"quiet_from": (now - timedelta(hours=1)).astimezone().strftime("%H:%M"),
                                   "quiet_to": (now + timedelta(hours=1)).astimezone().strftime("%H:%M"),
                                   "starts_nothing": True, "most_per_day": 1})




@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    ensure_db(tmp_path)
    return tmp_path


def _owner(ws: Path) -> str:
    """The owner, with a WhatsApp number but no reminders there, holding the seeded chat user."""
    from hirocli.domain.people import add_person, update_person

    owner = add_person(ws, name="Michel", whatsapp="+20 100 000 0000", role_id="owner")
    update_person(ws, owner.person_id, whatsapp_reminders=False)
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        conn.execute("UPDATE users SET person_id = ? WHERE id = ?", (owner.person_id, get_default_user_id(ws)))
        conn.commit()
    return owner.person_id


def _setup(ws: Path, limits: LimitsPreferences, monkeypatch: pytest.MonkeyPatch) -> tuple[PartNotices, Channels,
                                                                                            Any]:
    """The notices, the channels (what reached WhatsApp and the app), and the core's context."""
    monkeypatch.setattr(speak_module.switchboard, "mode", lambda system: switchboard.REAL)
    monkeypatch.setattr(permission_gate, "limits_of", lambda path: lambda: limits)
    channels = Channels()

    async def emit(frame: Any) -> None: ...

    ctx = with_send_lines(SimpleNamespace(workspace_path=ws, agent_manager=None, stop_event=asyncio.Event()), channels)
    hub = EventHub(gate=PermissionGate(ws, lambda: limits), workspace_path=ws)
    hub.route(DELIVERY, Delivery(ctx, emit).deliver)  # type: ignore[arg-type]
    return PartNotices(ws, hub), channels, ctx


def _kept(ws: Path) -> list[dict[str, Any]]:
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        rows = conn.execute("SELECT external_id, body, metadata FROM messages WHERE sender_type = 'agent'").fetchall()
    return [{"id": r[0], "body": r[1], "metadata": json.loads(r[2])} for r in rows]


def _on_pages(ws: Path) -> list[str]:
    """What the admin's chat and the devices list of the owner's conversations."""
    with sqlite3.connect(str(data_db_path(ws))) as conn:
        channels = [r[0] for r in conn.execute("SELECT DISTINCT channel_id FROM messages")]
    return [m["id"] for c in channels for m in message_store._sync_history(ws, c, limit=None)]


async def test_a_part_down_reaches_the_owners_whatsapp_and_no_chat(
        ws: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    _owner(ws)
    notices, channels, _ctx = _setup(ws, OPEN, monkeypatch)

    assert await notices.send("devices", "down", 60) == SENT

    [kept] = _kept(ws)
    assert kept["body"].startswith("The devices channel keeps stopping, so it is down")
    # The house's notice: its own kind, never counted against the limits; its code names the part, so a newer notice
    # finds the copy it withdraws
    assert kept["metadata"]["said"] == {"kind": "part_state", "by": "house", "about": kept["metadata"]["said"]["about"],
                                        "why": "A part's state", "code": "devices"}
    # Hiro didn't say it: no page that shows the chat lists it, and no device is sent it
    assert channels.handed == [] and _on_pages(ws) == []
    # To the owner's WhatsApp although they chose no reminders there: a part down must reach them
    assert channels.calls[0]["message_id"].startswith("part:devices:down:")
    assert channels.calls == [{"to": "201000000000", "text": f"System message: {kept['body']}",
                               "message_id": channels.calls[0]["message_id"]}]
    named = [r for r in caplog.records if getattr(r, ATTRIBUTES, {}).get("story.name") == "core.part_state"]
    assert named and getattr(named[0], ATTRIBUTES)["story.title"] == "The devices channel is down, trying every 60 s"


async def test_with_whatsapp_away_it_is_said_not_sent_never_waiting(
        ws: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    # Live check, Dec 7, 2026: the line said the copy "waits" while a notice of the house is never kept to send later
    caplog.set_level(logging.INFO)
    _owner(ws)
    notices, channels, _ = _setup(ws, OPEN, monkeypatch)

    async def away(channel: str, call: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        raise ChannelCallError("WhatsApp isn't running in HiroLeague", "not_running")

    monkeypatch.setattr(channels, "call_channel", away)
    assert await notices.send("devices", "down", 60) == NOT_SENT

    lines = [r.getMessage() for r in caplog.records if "WhatsApp copy" in r.getMessage()]
    assert lines and "isn't sent" in lines[0] and "waits" not in lines[0]
    assert any(r.name == "DELIVERY" and r.levelno == logging.INFO and "not sent on WhatsApp" in r.getMessage()
               for r in caplog.records)
    [kept] = _kept(ws)
    # Its row says the copy wasn't sent, for good: a notice of the house never waits (Ground B, phase 8)
    assert kept["metadata"]["places"]["whatsapp"]["state"] == "refused"


async def test_in_quiet_hours_it_waits_for_them_to_end(
        ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _owner(ws)
    # Quiet hours, Hiro starts nothing, one a day: none of Hiro's limits holds the house's notice
    notices, channels, _ctx = _setup(ws, _quiet_now(), monkeypatch)

    assert await notices.send("whatsapp", "down", 600) == SENT
    [down] = _kept(ws)
    assert channels.calls == []  # the copy waits for quiet hours to end, as its place's earliest time
    assert down["metadata"]["places"]["whatsapp"]["state"] == "waiting" and "earliest" in down["metadata"]["places"][
        "whatsapp"]

    # Back before the end: neither copy is sent; the "down" notice's waiting copy is withdrawn
    assert await notices.send("whatsapp", "back", 0) == NOT_SENT
    [down] = _kept(ws)
    assert down["metadata"]["places"]["whatsapp"]["state"] == "withdrawn"
    assert channels.calls == []


async def test_the_waiting_copy_goes_when_quiet_hours_end(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _owner(ws)
    notices, channels, ctx = _setup(ws, _quiet_now(), monkeypatch)
    soon = (utc_now() + timedelta(hours=1)).replace(microsecond=0)
    monkeypatch.setattr(permission_gate, "quiet_until", lambda now, a, b: soon if now < soon else None)

    assert await notices.send("gateway", "down", 60) == SENT
    assert channels.calls == []
    # WhatsApp's outbox looks again when quiet hours end (kept in the job table: a restart keeps it too)
    job = wake_ups.get(ws, outbox.PART, "whatsapp")
    assert job is not None and job.at == soon
    # Quiet hours end: the outbox's round sends it
    monkeypatch.setattr(outbound_pipeline, "utc_now", lambda: soon + timedelta(seconds=1))
    monkeypatch.setattr(reply_delivery, "utc_now", lambda: soon + timedelta(seconds=1))
    await outbox.Outbox(ws, ctx.send_lines).run_job(JobRun(ws, job))
    assert len(channels.calls) == 1 and channels.calls[0]["text"].startswith("System message: The phones' gateway keeps stopping")


async def test_with_no_owner_nobody_is_told_and_it_says_so(
        ws: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    from hirocli.domain.people import add_person

    add_person(ws, name="Maro", role_id="adult")  # a family list with no owner yet
    caplog.set_level(logging.WARNING, logger="PARTS")
    notices, channels, _ctx = _setup(ws, OPEN, monkeypatch)
    assert await notices.send("devices", "down", 60) == "no owner"
    assert channels.calls == [] and _kept(ws) == []
    assert any(r.levelno == logging.WARNING and "nobody told" in r.getMessage() for r in caplog.records)


async def test_the_title_says_the_part_and_its_state() -> None:
    assert notice_title("devices", "down", 60) == "The devices channel is down, trying every 60 s"
    assert notice_title("whatsapp", "back", 0) == "WhatsApp is back"


async def test_a_connection_down_and_back_is_told_with_its_times(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(part_notices, "BACK_WAIT_S", 0.0)
    _owner(ws)
    notices, channels, _ctx = _setup(ws, OPEN, monkeypatch)
    until = utc_now()
    since = until - timedelta(days=2)

    assert await notices.send_link("whatsapp", "down", since, None, "Update Hiro.") == NOT_SENT
    assert await notices.send_link("whatsapp", "back", since, until, "") == SENT

    # Only the return is sent, since the first could arrive no sooner than it: the pages' bar says WhatsApp is down
    [back] = [k["body"] for k in _kept(ws)]
    assert back == f"I'm back. I was off WhatsApp from {human_datetime(since)} until {human_datetime(until)}."
    assert [c["text"] for c in channels.calls] == [f"System message: {back}"]


async def test_a_return_the_missed_messages_notice_said_is_not_said_again(
        ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(part_notices, "BACK_WAIT_S", 0.0)
    _owner(ws)
    notices, channels, _ctx = _setup(ws, OPEN, monkeypatch)
    until = utc_now() - timedelta(seconds=5)
    await notices.send("devices", "back", 0)  # any row of the owner's chat, made the missed-messages notice below
    with sqlite3.connect(str(data_db_path(ws))) as conn:  # the owner's missed-messages notice, kept after the return
        conn.execute("UPDATE messages SET metadata = json_set(metadata, '$.said.kind', 'missed_notice')")
        conn.commit()
    sent = len(channels.calls)

    assert await notices.send_link("whatsapp", "back", until - timedelta(days=1), until, "") == "said already"
    assert len(channels.calls) == sent


# --- An AI profile close to its daily limit (the live reply speed's fix list, 7) ---


def _close(monkeypatch: pytest.MonkeyPatch, day_ends_in: timedelta = timedelta(hours=8)) -> None:
    warning = LimitWarning("hiro-chat", "Hiro's chat", 4.1, 5.0, False, "Neon", "hiro-chat:2026-12-24:5",
                           utc_now() + day_ends_in)
    monkeypatch.setattr(part_notices, "warning_for", lambda _path, profile_id: warning)


async def test_a_limit_that_is_close_reaches_the_owners_whatsapp_once(
        ws: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    _owner(ws)
    notices, channels, _ctx = _setup(ws, OPEN, monkeypatch)
    _close(monkeypatch)
    said = DomainEvent(DomainEventType.AI_LIMIT_CLOSE, ws, {"profile_id": "hiro-chat"})
    await notices.limit_close(said)
    await notices.limit_close(said)  # after a restart: the notice's id keeps it from going twice

    words = ("Hiro's chat is close to its daily limit: $4.10 of $5 used today. Once it is used, it goes on with Neon "
             "until midnight.")
    [kept] = _kept(ws)
    assert kept["body"] == words and [c["text"] for c in channels.calls] == [f"System message: {words}"]
    assert kept["metadata"]["said"]["by"] == "house" and _on_pages(ws) == []  # no limit of Hiro's counts it
    titles = {getattr(r, ATTRIBUTES).get("story.title") for r in caplog.records if hasattr(r, ATTRIBUTES)}
    assert "Hiro's chat is close to its daily limit" in titles


async def test_a_limit_that_starts_again_before_quiet_hours_end_sends_nothing(
        ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _owner(ws)
    notices, channels, _ctx = _setup(ws, _quiet_now(), monkeypatch)
    _close(monkeypatch, day_ends_in=timedelta(minutes=30))  # quiet hours end in an hour
    assert await notices.send_limit("hiro-chat") == NOT_SENT
    assert _kept(ws) == [] and channels.calls == []


async def test_an_owner_with_no_whatsapp_number_is_sent_nothing_and_it_says_why(
        ws: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    from hirocli.domain.people import update_person

    caplog.set_level(logging.INFO, logger="DELIVERY")
    update_person(ws, _owner(ws), whatsapp="")
    notices, channels, _ctx = _setup(ws, OPEN, monkeypatch)
    assert await notices.send("devices", "down", 60) == NOT_SENT
    assert _kept(ws) == [] and channels.calls == [] and channels.handed == []
    assert any("has no WhatsApp number" in r.getMessage() for r in caplog.records)


async def test_a_limit_raised_meanwhile_says_nothing(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _owner(ws)
    notices, channels, _ctx = _setup(ws, OPEN, monkeypatch)
    monkeypatch.setattr(part_notices, "warning_for", lambda _path, _profile_id: None)
    assert await notices.send_limit("hiro-chat") == "no longer close"
    assert _kept(ws) == [] and channels.calls == []


async def test_a_part_down_or_back_makes_the_phones_read_their_warning_again(
        ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    said: list[DomainEvent] = []

    class Bus:
        def publish(self, event: DomainEvent) -> None:
            said.append(event)

    monkeypatch.setattr(part_notices, "get_domain_event_bus", Bus)
    notices, _channels, _ctx = _setup(ws, OPEN, monkeypatch)

    async def nothing(*_: Any) -> str:
        return SENT

    monkeypatch.setattr(notices, "send", nothing)
    monkeypatch.setattr(notices, "send_link", nothing)
    notices.tell("devices", "down", 60)
    now = utc_now()
    notices.tell_link("whatsapp", "down", now, now, "")
    await asyncio.sleep(0)

    assert [(e.type, e.workspace_path) for e in said] == [(DomainEventType.PROBLEMS_CHANGED, ws)] * 2
