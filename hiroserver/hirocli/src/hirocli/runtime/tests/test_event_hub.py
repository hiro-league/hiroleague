"""The event hub (Hiro Row 1 - Mind A, phase 3): every event comes in one shape and goes to its kind's route; a
person's message takes the hub's path into today's conversation turn."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk.constants import MESSAGE_TYPE_MESSAGE
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons.logging_foundation import story
from hiro_commons.logging_foundation.line import ATTRIBUTES

from hirocli.domain.conversation_channel import _list_channels
from hirocli.domain.data_store import get_default_user_id
from hirocli.runtime.chat_writer import PERSON_ID_METADATA_KEY
from hirocli.runtime.communication_manager import CommunicationManager
from hirocli.runtime.event_hub import (
    CHOSEN_BY_HIRO,
    CHOSEN_BY_PERSON,
    CONVERSATION_TURN,
    KINDS,
    PERSON_MESSAGE,
    Event,
    EventHub,
    EventKind,
    EventNotRouted,
)
from hirocli.runtime.inbound_pipeline import InboundPipeline


def _hub_recording() -> tuple[EventHub, list[tuple[Event, str | None]]]:
    """A hub whose conversation turn route records each event and the story it ran in."""
    seen: list[tuple[Event, str | None]] = []

    async def turn(event: Event) -> None:
        seen.append((event, story.current_id()))

    hub = EventHub()
    hub.route(CONVERSATION_TURN, turn)
    return hub, seen


def _routed_lines(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "HUB" and "routed to a conversation turn" in r.getMessage()]


def test_a_persons_message_is_declared_as_their_moment_with_no_wording() -> None:
    event = PERSON_MESSAGE.event(for_person="p1", sending_id="m1", carries={"message": "hi"})
    assert (event.kind, event.chosen_by, event.wants_wording) == ("person_message", CHOSEN_BY_PERSON, False)
    assert (event.for_person, event.sending_id, event.carries) == ("p1", "m1", {"message": "hi"})
    assert PERSON_MESSAGE.route == CONVERSATION_TURN and PERSON_MESSAGE in KINDS


def test_the_hub_routes_an_event_in_the_story_it_came_in_and_says_so(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="HUB")
    hub, seen = _hub_recording()
    event = PERSON_MESSAGE.event(for_person="p1", sending_id="msg-1")

    async def receive_in_story() -> None:
        with story.begin("server.receive", story_id="msg-1"):
            await hub.receive(event)

    asyncio.run(receive_in_story())

    assert seen == [(event, story.id_for("msg-1"))]
    [line] = _routed_lines(caplog)
    assert line.levelno == logging.INFO
    assert line.getMessage() == "🔀 Hub: a person's message routed to a conversation turn"
    assert {
        "event_kind": "person_message", "event_route": CONVERSATION_TURN, "chosen_by": CHOSEN_BY_PERSON,
        "for_person": "p1", "sending_id": "msg-1",
    }.items() <= getattr(line, ATTRIBUTES).items()


def test_an_event_of_a_kind_never_declared_is_refused_with_an_error_line(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="HUB")
    hub, seen = _hub_recording()
    stray = Event(kind="nobody_declared_me", for_person="p1", chosen_by=CHOSEN_BY_HIRO, sending_id="s1")

    with pytest.raises(EventNotRouted):
        asyncio.run(hub.receive(stray))

    assert seen == []
    [line] = [r for r in caplog.records if r.name == "HUB"]
    assert line.levelno == logging.ERROR and "its kind was never declared" in line.getMessage()
    assert getattr(line, ATTRIBUTES)["event_kind"] == "nobody_declared_me"


def test_an_event_whose_route_no_part_runs_is_refused(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="HUB")
    with pytest.raises(EventNotRouted):
        asyncio.run(EventHub().receive(PERSON_MESSAGE.event(for_person="p1", sending_id="m1")))
    [line] = [r for r in caplog.records if r.name == "HUB"]
    assert line.levelno == logging.ERROR and "no part runs the route" in line.getMessage()


def test_a_kind_is_declared_once_and_a_route_registered_once() -> None:
    with pytest.raises(ValueError):
        EventHub((PERSON_MESSAGE, PERSON_MESSAGE))
    hub, _ = _hub_recording()
    with pytest.raises(ValueError):
        hub.route(CONVERSATION_TURN, lambda event: asyncio.sleep(0))
    with pytest.raises(ValueError):
        EventKind("odd", "an odd thing", CONVERSATION_TURN, "the cat", wording=False)


def _message(msg_id: str, channel_id: int) -> UnifiedMessage:
    return UnifiedMessage(
        message_type=MESSAGE_TYPE_MESSAGE,
        routing=MessageRouting(id=msg_id, channel="devices", direction="inbound", sender_id="device-1",
                               metadata={"chat_channel_id": f"server-{channel_id}"}),
        content=[ContentItem(content_type="text", body="hello Hiro")],
    )


def test_a_kept_chat_message_reaches_its_turn_through_the_hub(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """The inbound pipeline checks who wrote, saves the message, ticks it, then hands it to the hub as a person's
    message: the turn route gets the message itself and its row, as the turn got them before the hub."""
    caplog.set_level(logging.DEBUG, logger="HUB")
    get_default_user_id(tmp_path)  # no family list yet: a paired device writes as the owner, in the seeded General
    general = _list_channels(tmp_path)[0]
    hub, seen = _hub_recording()
    emitted: list[Any] = []

    async def emit(msg: UnifiedMessage) -> None:
        emitted.append(msg)

    ctx = SimpleNamespace(workspace_path=tmp_path, device_names=SimpleNamespace(resolve=lambda d: d))
    pipeline = InboundPipeline(ctx, hub, emit)  # type: ignore[arg-type]
    asyncio.run(pipeline.receive(_message("msg-hub-1", general.id).model_dump(mode="json")))

    [(event, story_id)] = seen
    assert story_id == story.id_for("msg-hub-1")  # the message's own story, though it came in none
    message = event.carries["message"]
    assert (event.kind, event.sending_id, message.routing.id) == ("person_message", "msg-hub-1", "msg-hub-1")
    assert event.for_person == str(message.routing.metadata[PERSON_ID_METADATA_KEY] or "")
    assert isinstance(event.carries["inbound_pk"], int)
    assert len(emitted) == 1  # the tick went out before the turn, as before
    assert len(_routed_lines(caplog)) == 1


def test_the_communication_managers_route_starts_todays_turn(tmp_path: Path) -> None:
    """The server's hub: the communication manager runs the conversation turn route, which starts the agent's turn
    with the message and its row, as the inbound pipeline did before the hub."""
    turns: list[tuple[str, int | None]] = []

    class _Agent:
        async def handle(self, msg: UnifiedMessage, *, inbound_pk: int | None = None) -> None:
            turns.append((msg.routing.id, inbound_pk))

    async def route_one() -> None:
        ctx = SimpleNamespace(workspace_path=tmp_path, device_names=SimpleNamespace(resolve=lambda d: d))
        manager = CommunicationManager(ctx, sink=SimpleNamespace())  # type: ignore[arg-type]
        manager.attach_agent_manager(_Agent())  # type: ignore[arg-type]
        await manager.hub.receive(PERSON_MESSAGE.event(
            for_person="p1", sending_id="msg-2", carries={"message": _message("msg-2", 1), "inbound_pk": 42}))
        await asyncio.sleep(0)  # the turn runs in a kept task, as before

    asyncio.run(route_one())
    assert turns == [("msg-2", 42)]
