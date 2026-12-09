"""One outbox (Ground B, phase 10): every message is saved with its places before any send, only a send line hands a
place over, and what can't go now waits for its channel's outbox job.

- A message's places are saved before the first one is handed over.
- A place of a kind that doesn't wait ends refused before the one way to speak answers, and its asker hears why.
- A place that can't go now waits with its failures counted and its next try set; its channel's outbox job is due
  then, and a round hands it over (oldest first) or expires it past its trying time.
- At start, before any send line opens, no place stays handed over: WhatsApp's become unsure (never sent again), the
  device app's wait again, and the device app's outbox is due.
- A device that connects makes the device app's waiting places due now.
- Each message's one delivery state from before becomes its one place, once: a second run changes nothing.

The channels are stand-ins: nothing beyond this computer is reached.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_commons import switchboard
from hiro_commons.timestamps import utc_iso, utc_now

from hirocli.domain import reply_delivery, wake_ups
from hirocli.domain.conversation_channel import person_conversation
from hirocli.domain.data_store import chat_user_id, data_db_path, ensure_data_db
from hirocli.domain.message_store import save_message
from hirocli.domain.people import add_person
from hirocli.runtime import outbox
from hirocli.runtime import speak as speak_module
from hirocli.runtime.scheduler import JobRun, Later
from hirocli.runtime.speak import APP_MESSAGE, REMINDER, Saying, speak
from hirocli.runtime.tests.send_lines import Channels, with_send_lines

pytestmark = pytest.mark.asyncio

NUMBER = "201112223334"


@pytest.fixture
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.setattr(speak_module.switchboard, "mode", lambda system: switchboard.REAL)
    person = add_person(tmp_path, name="Joe", role_id="kid", whatsapp=f"+{NUMBER}")
    from hirocli.domain.people import update_person

    update_person(tmp_path, person.person_id, whatsapp_reminders=True)
    user_id = chat_user_id(tmp_path, person.person_id, owner=False)
    return SimpleNamespace(path=tmp_path, person=person.person_id,
                           conversation=int(person_conversation(tmp_path, user_id).id))


def _ctx(ws: SimpleNamespace, channels: Channels) -> Any:
    return with_send_lines(SimpleNamespace(workspace_path=ws.path, agent_manager=None), channels)


def _places(ws: SimpleNamespace, external_id: str) -> dict[str, Any]:
    with sqlite3.connect(str(data_db_path(ws.path))) as conn:
        row = conn.execute("SELECT metadata FROM messages WHERE external_id = ?", (external_id,)).fetchone()
    return json.loads(row[0])["places"]


async def test_a_reminders_places_are_saved_before_any_is_handed_over(ws: SimpleNamespace) -> None:
    channels = Channels()
    seen: list[dict[str, Any]] = []
    sends = channels.call_channel

    async def call_channel(channel: str, name: str, params: dict[str, Any], *, timeout: float) -> Any:
        seen.append(_places(ws, "rem-1"))  # what the row held when WhatsApp was called
        return await sends(channel, name, params, timeout=timeout)

    channels.call_channel = call_channel  # type: ignore[method-assign]
    spoken = await speak(_ctx(ws, channels), Saying(kind=REMINDER.name, for_person=ws.person, words="Dentist at 4 PM",
                                                    sending_id="rem-1"))
    assert seen and set(seen[0]) == {"whatsapp", "devices"} and seen[0]["whatsapp"]["state"] == "handed_over"
    assert seen[0]["devices"]["state"] == "waiting"  # saved before it was handed over
    places = _places(ws, "rem-1")
    assert (places["whatsapp"]["state"], places["devices"]["state"]) == ("sent", "sent")
    assert spoken.sent_to == ["whatsapp", "app"] and channels.handed[0]["routing"]["id"] == "rem-1"


async def test_a_kind_that_doesnt_wait_is_refused_at_once_and_says_why(ws: SimpleNamespace) -> None:
    channels = Channels(connected=False)
    spoken = await speak(_ctx(ws, channels), Saying(kind=APP_MESSAGE.name, for_person=ws.person, by="HomeHiro",
                                                    words="Joe is home", sending_id="app-1"))
    assert spoken.whatsapp == reply_delivery.REFUSED and spoken.error == "WhatsApp isn't running in HiroLeague"
    assert _places(ws, "app-1")["whatsapp"]["state"] == "refused"
    assert wake_ups.get(ws.path, outbox.PART, "whatsapp") is None  # nothing waits: no outbox job


async def test_a_place_that_cant_go_waits_and_its_outbox_hands_it_over_later(ws: SimpleNamespace) -> None:
    channels = Channels(connected=False)
    ctx = _ctx(ws, channels)
    spoken = await speak(ctx, Saying(kind=REMINDER.name, for_person=ws.person, words="Dentist", sending_id="rem-2"))
    assert spoken.whatsapp == reply_delivery.WAITING
    place = reply_delivery.by_external_id(ws.path, "rem-2", "whatsapp")
    assert place is not None and place.failures == 1 and place.next_try > utc_now() + timedelta(seconds=50)
    job = wake_ups.get(ws.path, outbox.PART, "whatsapp")
    assert job is not None and abs((job.at - place.next_try).total_seconds()) < 1  # due at its next try

    # Its next try: WhatsApp is back, the round hands it over; nothing waits, so the job ends
    channels.connected = True
    reply_delivery.due_now(ws.path, "whatsapp", utc_now())
    assert await outbox.Outbox(ws.path, ctx.send_lines).run_job(JobRun(ws.path, job)) is None
    assert _places(ws, "rem-2")["whatsapp"]["state"] == "sent" and channels.calls[0]["to"] == NUMBER


async def test_a_round_comes_back_at_the_next_try_and_expires_past_the_trying_time(ws: SimpleNamespace) -> None:
    channels = Channels(connected=False)
    ctx = _ctx(ws, channels)
    now = utc_now()
    for n, until in enumerate((now + timedelta(hours=1), now - timedelta(seconds=1))):
        await save_message(ws.path, external_id=f"m-{n}", channel_id=ws.conversation, sender_type="agent",
                           sender_id="server", content_type="text", body="Dentist",
                           metadata=reply_delivery.waiting("whatsapp", to=NUMBER, until=until))
    job = wake_ups.Job(outbox.PART, "whatsapp", now)
    later = await outbox.Outbox(ws.path, ctx.send_lines).run_job(JobRun(ws.path, job))
    assert isinstance(later, Later) and later.at > now  # the one still trying comes back at its next try
    assert _places(ws, "m-0")["whatsapp"]["state"] == "waiting" and _places(ws, "m-1")["whatsapp"]["state"] == "expired"


async def test_at_start_no_place_stays_handed_over(ws: SimpleNamespace) -> None:
    until = utc_now() + timedelta(hours=1)
    places = {"whatsapp": reply_delivery.place(until=until, to=NUMBER), "devices": reply_delivery.place(until=until)}
    for place in places.values():
        place["state"] = reply_delivery.HANDED_OVER  # the core stopped while both were handed over
    await save_message(ws.path, external_id="rem-3", channel_id=ws.conversation, sender_type="agent",
                       sender_id="server", content_type="text", body="Dentist", metadata={"places": places})

    settled = outbox.settle_handed_over(ws.path)
    assert settled == {reply_delivery.UNSURE: 1, reply_delivery.WAITING: 1}
    assert {k: v["state"] for k, v in _places(ws, "rem-3").items()} == {"whatsapp": "unsure", "devices": "waiting"}
    assert wake_ups.get(ws.path, outbox.PART, "devices") is not None  # the app's copy goes again
    assert wake_ups.get(ws.path, outbox.PART, "whatsapp") is None  # WhatsApp's is never sent twice

    channels = Channels()
    reply_delivery.due_now(ws.path, "whatsapp", utc_now())
    await _ctx(ws, channels).send_lines.resend_waiting("whatsapp")
    assert channels.calls == []


async def test_a_device_that_connects_makes_the_apps_waiting_places_due(ws: SimpleNamespace) -> None:
    from hirocli.runtime.infra_event_handlers import InfraEventHandlers

    later = utc_now() + timedelta(minutes=30)
    place = reply_delivery.place(until=later + timedelta(hours=1), now=later)
    await save_message(ws.path, external_id="rem-4", channel_id=ws.conversation, sender_type="agent",
                       sender_id="server", content_type="text", body="Dentist", metadata={"places": {"devices": place}})
    ctx = _ctx(ws, Channels())
    ctx.outbox = outbox.Outbox(ws.path, ctx.send_lines)
    ctx.device_passes = SimpleNamespace(seen=lambda device_id: None)
    ctx.device_links = {}
    await InfraEventHandlers(ctx).handle_device_connected("devices", "device_connected", {"device_id": "phone-1"})
    for _ in range(200):
        job = wake_ups.get(ws.path, outbox.PART, "devices")
        if job is not None:
            break
        await asyncio.sleep(0.01)
    assert job is not None and job.at <= utc_now()
    row = reply_delivery.by_external_id(ws.path, "rem-4", "devices")
    assert row is not None and row.next_try <= utc_now()


def test_each_old_delivery_state_becomes_one_place_once(tmp_path: Path) -> None:
    ensure_data_db(tmp_path)
    saved = utc_iso(utc_now() - timedelta(minutes=3))
    with sqlite3.connect(str(data_db_path(tmp_path))) as conn:
        conn.execute("INSERT INTO messages (external_id, channel_id, sender_type, sender_id, content_type, body, "
                     "metadata, created_at) VALUES ('old-1', 1, 'agent', 'server', 'text', 'Hi', ?, ?)",
                     (json.dumps({"delivery": "sent", "delivery_channel": "whatsapp", "delivery_to": NUMBER,
                                  "sent_to": ["whatsapp"]}), saved))
        conn.execute("INSERT INTO messages (external_id, channel_id, sender_type, sender_id, content_type, body, "
                     "metadata, created_at) VALUES ('old-2', 1, 'agent', 'server', 'text', 'Hi', ?, ?)",
                     (json.dumps({"delivery": "waiting", "delivery_channel": "devices", "in_reply_to": "m"}), saved))
        before = conn.execute("SELECT count(*) FROM messages").fetchone()[0]
        assert reply_delivery.places_for_old_states(conn) == 2
        first = dict(conn.execute("SELECT external_id, metadata FROM messages").fetchall())
        assert reply_delivery.places_for_old_states(conn) == 0  # a second run changes nothing
        assert dict(conn.execute("SELECT external_id, metadata FROM messages").fetchall()) == first
        assert conn.execute("SELECT count(*) FROM messages").fetchone()[0] == before
    one, two = json.loads(first["old-1"]), json.loads(first["old-2"])
    assert "delivery" not in one and one["places"]["whatsapp"]["state"] == "sent"
    assert one["places"]["whatsapp"]["to"] == NUMBER and one["sent_to"] == ["whatsapp"]
    assert two["places"]["devices"]["state"] == "waiting" and two["in_reply_to"] == "m"
