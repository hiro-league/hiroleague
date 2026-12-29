"""Permissions phase 3, Hiro per person: a turn is its writer's, in a conversation and a memory group of their own; a
stranger's message leaves nothing; a device shows and gets only its own person's conversations."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk.constants import MESSAGE_TYPE_MESSAGE
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_memory.graph.group_scope import memory_group_id

from hirocli.admin.features.chat_channels.service import ChatChannelsService
from hirocli.domain import pairing, people
from hirocli.domain.access import set_rights
from hirocli.domain.conversation_channel import (
    _get_channel_by_id,
    _list_channels,
    parse_chat_channel_id,
    person_conversation,
)
from hirocli.domain.data_store import chat_user_id, data_db_path, get_default_user_id, person_of_chat_user
from hirocli.domain.db import _give_devices_to_owner, db_path, ensure_db
from hirocli.domain.memory import speaker_name
from hirocli.domain.pairing import ApprovedDevice, upsert_approved_device
from hirocli.domain.people import add_person
from hirocli.domain.talkers import chat_user_people, talking_numbers
from hirocli.runtime import agent_manager as am
from hirocli.runtime.chat_writer import PERSON_ID_METADATA_KEY, NotAllowed, writer_of
from hirocli.runtime.device_targeting import DeviceTargeting
from hirocli.runtime.event_hub import CONVERSATION_TURN, EventHub
from hirocli.runtime.inbound_pipeline import InboundPipeline
from hirocli.runtime.outbound_pipeline import _device_targets
from hirocli.runtime.request_handler import (
    CALLER_DEVICE,
    RequestContext,
    RequestHandler,
    device_caller,
    RequestRefused,
)
from hirocli.runtime import request_methods
from hirocli.runtime.problems import Problem
from hirocli.runtime.request_methods import (
    DEVICE_RIGHTS,
    handle_channels_list,
    handle_messages_emojis,
    handle_messages_history,
    handle_messages_react,
    handle_problems_list,
)
from hirocli.runtime.running_work import RunningWork
from hirocli.tools.conversation import ConversationChannelListTool

# The locked map: Adult and Kid talk, and see their own conversations
_ADULT = ["assistant.talk", "conversations.see:own", "conversations.change:own", "memories.see:own"]


class _Bus:
    def publish(self, _event: Any) -> None:
        pass


@pytest.fixture
def family(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A workspace with the owner (Misho, a number), an Adult who may talk (Mona, a number), a Kid with no grants
    (Mark), and a device for each of Misho and Mona."""
    monkeypatch.setattr(people, "get_domain_event_bus", _Bus)
    monkeypatch.setattr(pairing, "get_domain_event_bus", _Bus)
    misho = add_person(tmp_path, name="Misho", role_ids=["owner"], whatsapp="201000000001")
    mona = add_person(tmp_path, name="Mona", role_ids=["adult"], whatsapp="201000000002")
    mark = add_person(tmp_path, name="Mark", role_ids=["kid"], whatsapp="201000000003")
    set_rights(tmp_path, "adult", "hiroleague", _ADULT)
    get_default_user_id(tmp_path)  # data.db made, with the seeded user and its General
    for device_id, person in (("dev-misho", misho), ("dev-mona", mona)):
        upsert_approved_device(
            tmp_path,
            ApprovedDevice(device_id=device_id, device_public_key="pk", paired_at="2026-11-24T10:00:00Z",
                           person_id=person.person_id),
        )
    return SimpleNamespace(path=tmp_path, misho=misho, mona=mona, mark=mark)


def _whatsapp(number: str, text: str = "hi") -> UnifiedMessage:
    return UnifiedMessage(
        message_type=MESSAGE_TYPE_MESSAGE,
        routing=MessageRouting(channel="whatsapp", direction="inbound", sender_id="1234567890@lid",
                               metadata={"sender_number": number}),
        content=[ContentItem(content_type="text", body=text)],
    )


def _from_device(device_id: str, channel_id: int, text: str = "hi") -> UnifiedMessage:
    return UnifiedMessage(
        message_type=MESSAGE_TYPE_MESSAGE,
        routing=MessageRouting(channel="devices", direction="inbound", sender_id=device_id,
                               metadata={"chat_channel_id": f"server-{channel_id}"}),
        content=[ContentItem(content_type="text", body=text)],
    )


class _Run:
    """The pipeline's two outputs: the ack it emits and the message it hands the agent."""

    def __init__(self) -> None:
        self.emitted: list[UnifiedMessage] = []
        self.ran: list[UnifiedMessage] = []

    async def emit(self, msg: UnifiedMessage) -> None:
        self.emitted.append(msg)

    async def run(self, msg: UnifiedMessage, **_: Any) -> None:
        self.ran.append(msg)


def _ctx(path: Path) -> SimpleNamespace:
    return SimpleNamespace(workspace_path=path, running_work=RunningWork(), device_names=SimpleNamespace(resolve=lambda device_id: device_id))


def _hub_to(run: Any) -> EventHub:
    """A hub whose conversation turn route hands the message to `run`, as the communication manager's does."""
    hub = EventHub()
    hub.route(CONVERSATION_TURN, lambda event: run(event.carries["message"], inbound_pk=event.carries["inbound_pk"]))
    return hub

def _receive(path: Path, msg: UnifiedMessage, **kw: Any) -> _Run:
    out = _Run()
    pipeline = InboundPipeline(_ctx(path), _hub_to(out.run), out.emit)
    asyncio.run(pipeline.receive(msg.model_dump(mode="json"), **kw))
    return out


def _rows(path: Path, table: str) -> int:
    with sqlite3.connect(str(data_db_path(path))) as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# -- the chat user and the memory group ------------------------------------------------------------------------------


def test_the_owner_keeps_the_seeded_user_and_a_second_person_gets_their_own(family: SimpleNamespace) -> None:
    seeded = get_default_user_id(family.path)
    assert chat_user_id(family.path, family.misho.person_id, owner=True) == seeded
    mona = chat_user_id(family.path, family.mona.person_id, owner=False)
    assert mona != seeded
    assert chat_user_id(family.path, family.mona.person_id, owner=False) == mona  # made once
    assert person_of_chat_user(family.path, seeded) == family.misho.person_id
    # Memory is keyed by the chat user: Mona's turns recall and write her own group, never the owner's
    assert memory_group_id(mona, "hiro") != memory_group_id(seeded, "hiro")


def test_memory_names_each_person_and_the_owner_keeps_the_preference(family: SimpleNamespace) -> None:
    seeded = chat_user_id(family.path, family.misho.person_id, owner=True)
    mona = chat_user_id(family.path, family.mona.person_id, owner=False)
    assert speaker_name(family.path, seeded, "Misho H") == "Misho H"
    assert speaker_name(family.path, mona, "Misho H") == "Mona"


# -- who may write ---------------------------------------------------------------------------------------------------


def _names(workspace_path: Path, user_ids: list[int]) -> dict[int, str]:
    return {uid: p.name if p else "" for uid, p in chat_user_people(workspace_path, user_ids).items()}


def test_each_chat_says_whose_it_is(family: SimpleNamespace) -> None:
    owner = get_default_user_id(family.path)
    assert _names(family.path, [owner]) == {owner: "Misho"}  # the seeded user, before the owner talks
    chat_user_id(family.path, family.misho.person_id, owner=True)
    mona = chat_user_id(family.path, family.mona.person_id, owner=False)
    assert _names(family.path, [owner, mona]) == {owner: "Misho", mona: "Mona"}
    people.remove_person(family.path, family.mona.person_id)
    assert _names(family.path, [mona]) == {mona: ""}


def test_the_chats_page_is_told_which_chats_are_the_signed_in_persons(
    family: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = get_default_user_id(family.path)
    mona = chat_user_id(family.path, family.mona.person_id, owner=False)
    person_conversation(family.path, mona)
    monkeypatch.setattr(ChatChannelsService, "_workspace_path", lambda _self, _ws: family.path)
    everyones = SimpleNamespace(channels=[c.model_dump() for c in _list_channels(family.path)])
    monkeypatch.setattr(ConversationChannelListTool, "execute", lambda _self, **_: everyones)

    def mine(person_id: str) -> list[int]:
        listed = ChatChannelsService().list_channels("ws", person_id=person_id)
        assert listed.ok and listed.data is not None and len(listed.data) == 2
        return [row["user_id"] for row in listed.data if row["mine"]]

    assert mine(family.misho.person_id) == [owner]  # the seeded user, before the owner talks
    assert mine(family.mona.person_id) == [mona]
    assert mine(family.mark.person_id) == []  # never talked to Hiro


def test_with_no_family_list_a_chat_is_nobodys_by_name(tmp_path: Path) -> None:
    owner = get_default_user_id(tmp_path)
    assert _names(tmp_path, [owner]) == {owner: ""}


def test_a_second_person_talks_in_a_conversation_of_their_own(family: SimpleNamespace) -> None:
    out = _receive(family.path, _whatsapp(family.mona.whatsapp))
    assert len(out.ran) == 1
    meta = out.ran[0].routing.metadata
    assert meta[PERSON_ID_METADATA_KEY] == family.mona.person_id
    channel = _get_channel_by_id(family.path, parse_chat_channel_id(meta["chat_channel_id"]))
    assert channel is not None
    assert channel.user_id == chat_user_id(family.path, family.mona.person_id, owner=False)
    assert channel.user_id != get_default_user_id(family.path)


def test_the_owner_on_whatsapp_lands_in_their_general_as_before(family: SimpleNamespace) -> None:
    general = _list_channels(family.path)[0]
    out = _receive(family.path, _whatsapp(family.misho.whatsapp))
    assert out.ran[0].routing.metadata["chat_channel_id"] == f"server-{general.id}"


def test_a_strangers_message_leaves_nothing(family: SimpleNamespace) -> None:
    channels, users = _rows(family.path, "channels"), _rows(family.path, "users")
    out = _receive(family.path, _whatsapp("209999999999"))
    assert out.ran == [] and out.emitted == []  # not answered, not even acknowledged
    assert (_rows(family.path, "channels"), _rows(family.path, "users")) == (channels, users)


def test_someone_who_may_not_talk_is_dropped_too(family: SimpleNamespace) -> None:
    out = _receive(family.path, _whatsapp(family.mark.whatsapp))  # Kid: nothing granted in this workspace
    assert out.ran == [] and out.emitted == []


def test_a_device_cant_write_into_another_persons_conversation(family: SimpleNamespace) -> None:
    owners_general = _list_channels(family.path)[0]
    out = _receive(family.path, _from_device("dev-mona", owners_general.id))
    assert out.ran == []
    own = _receive(family.path, _from_device("dev-misho", owners_general.id))
    assert len(own.ran) == 1


def test_the_admin_writes_as_the_signed_in_person_only_in_their_own(family: SimpleNamespace) -> None:
    owners_general = _list_channels(family.path)[0]
    msg = _from_device("admin", owners_general.id)
    with pytest.raises(NotAllowed):
        writer_of(family.path, msg, person_id=family.mark.person_id)  # Mark may not talk
    writer = writer_of(family.path, msg, person_id=family.misho.person_id)  # the command line names the owner
    assert writer.person_id == family.misho.person_id
    with pytest.raises(NotAllowed):  # Ground B phase 11: a writer handed in as nobody is never the owner
        writer_of(family.path, msg, person_id="")


def test_with_no_family_list_the_admin_and_the_command_line_write_as_the_owner_before_setup(tmp_path: Path) -> None:
    get_default_user_id(tmp_path)
    msg = _from_device("admin", _list_channels(tmp_path)[0].id)
    writer = writer_of(tmp_path, msg, person_id="")
    assert (writer.person_id, writer.owner) == ("", True)


def test_with_no_family_list_a_device_is_the_owners(tmp_path: Path) -> None:
    get_default_user_id(tmp_path)
    general = _list_channels(tmp_path)[0]
    out = _receive(tmp_path, _from_device("dev-any", general.id))
    assert len(out.ran) == 1
    assert _receive(tmp_path, _whatsapp("201000000001")).ran == []  # but no stranger on a chat channel


def test_the_numbers_that_may_talk_are_those_of_people_who_may(family: SimpleNamespace) -> None:
    assert talking_numbers(family.path) == sorted([family.misho.whatsapp, family.mona.whatsapp])


# -- devices ---------------------------------------------------------------------------------------------------------


def test_devices_paired_before_phase_3_become_the_owners(family: SimpleNamespace) -> None:
    ensure_db(family.path)
    with sqlite3.connect(str(db_path(family.path))) as conn:
        conn.execute("UPDATE devices SET person_id = ''")
        assert _give_devices_to_owner(conn) == 2
        owners = {r[0] for r in conn.execute("SELECT person_id FROM devices")}
    assert owners == {family.misho.person_id}


def _device_request(path: Path, device_id: str, method: str) -> RequestContext:
    ctx = RequestContext(_ctx(path), _from_device(device_id, 1))
    ctx.caller = device_caller(path, device_id, DEVICE_RIGHTS.get(method, ("", "")))
    return ctx


def test_a_device_lists_only_its_persons_conversations(family: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    _receive(family.path, _whatsapp(family.mona.whatsapp))  # Mona's General
    monkeypatch.setattr("hirocli.domain.server_info.resolve_channel_capabilities", lambda *a, **k: {})
    seen = asyncio.run(handle_channels_list({}, _device_request(family.path, "dev-mona", "channels.list")))
    mona = chat_user_id(family.path, family.mona.person_id, owner=False)
    assert seen["channels"] and {c["user_id"] for c in seen["channels"]} == {mona}


def test_only_the_owners_phone_is_told_what_is_wrong_with_hiro(
        family: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    async def down(_ctx: object, *, with_critical: bool) -> list[Problem]:
        assert with_critical  # a phone has no bar above its pages
        return [Problem(id="part:whatsapp", title="WhatsApp is down", fix="Update Hiro.", tone="error", path="/extensions")]

    monkeypatch.setattr(request_methods, "of_hiro", down)
    told = {d: asyncio.run(handle_problems_list({}, _device_request(family.path, d, "problems.list")))["problems"]
            for d in ("dev-misho", "dev-mona")}
    assert told == {"dev-mona": [], "dev-misho": [
        {"id": "part:whatsapp", "title": "WhatsApp is down", "fix": "Update Hiro.", "since": None, "tone": "error"}]}


def test_another_persons_history_answers_as_not_found(family: SimpleNamespace) -> None:
    owners_general = _list_channels(family.path)[0]
    ctx = _device_request(family.path, "dev-mona", "messages.history")
    with pytest.raises(RequestRefused) as refused:
        asyncio.run(handle_messages_history({"channel_id": owners_general.id}, ctx))
    assert refused.value.code == "not_found"
    for method, ask in (("messages.emojis", handle_messages_emojis), ("messages.react", handle_messages_react)):
        with pytest.raises(RequestRefused) as refused:
            asyncio.run(ask({"channel_id": owners_general.id, "message_id": "m-1", "emoji": "❤️"},
                            _device_request(family.path, "dev-mona", method)))
        assert refused.value.code == "not_found"


def test_a_device_whose_person_lacks_the_right_is_refused(family: SimpleNamespace) -> None:
    set_rights(family.path, "adult", "hiroleague", ["assistant.talk"])  # no conversations.see
    with pytest.raises(RequestRefused) as refused:
        device_caller(family.path, "dev-mona", DEVICE_RIGHTS["channels.list"])
    assert refused.value.code == "not_allowed"
    with pytest.raises(RequestRefused):
        device_caller(family.path, "dev-mona", ("", ""))  # a method with no right: the owner's devices only
    assert device_caller(family.path, "dev-misho", ("", "")).person_id == family.misho.person_id


def test_the_request_handler_answers_a_refused_device_in_words(family: SimpleNamespace) -> None:
    set_rights(family.path, "adult", "hiroleague", ["assistant.talk"])
    handler = RequestHandler(_ctx(family.path))
    handler.register("channels.list", handle_channels_list, device_right=DEVICE_RIGHTS["channels.list"])
    request = UnifiedMessage(
        message_type="request",
        request_id="r-1",
        routing=MessageRouting(channel="devices", direction="inbound", sender_id="dev-mona"),
        content=[ContentItem(content_type="json", body='{"method": "channels.list", "params": {}}')],
    )

    async def emit(_m: UnifiedMessage) -> None:
        pass

    answer = asyncio.run(handler.handle(request, emit_outbound=emit, caller=CALLER_DEVICE))
    assert answer is not None
    assert "not_allowed" in answer.model_dump_json()


def test_a_reply_goes_only_to_its_persons_connected_devices(family: SimpleNamespace) -> None:
    targeting = DeviceTargeting(family.path)
    for device_id in ("dev-misho", "dev-mona"):
        targeting.connected(device_id)
    out = _receive(family.path, _whatsapp(family.mona.whatsapp))
    reply = UnifiedMessage(
        message_type=MESSAGE_TYPE_MESSAGE,
        routing=MessageRouting(channel="devices", direction="outbound", sender_id="server",
                               metadata=dict(out.ran[0].routing.metadata)),
        content=[ContentItem(content_type="text", body="hello")],
    )
    ctx = SimpleNamespace(device_targeting=targeting)
    assert asyncio.run(_device_targets(ctx, reply)) == ["dev-mona"]
    reply.routing.metadata.pop("chat_channel_id")
    assert asyncio.run(_device_targets(ctx, reply)) == []  # no conversation: no device
    reply.routing.recipient_id = "dev-misho"
    assert asyncio.run(_device_targets(ctx, reply)) is None  # it names its device: sent as it is


# -- the turn's story ------------------------------------------------------------------------------------------------


def test_the_turns_story_is_titled_with_its_person(monkeypatch: pytest.MonkeyPatch) -> None:
    named: list[tuple[str, str]] = []
    monkeypatch.setattr(am.story, "named", lambda name, title="", **_: named.append((name, title)))
    manager = am.AgentManager.__new__(am.AgentManager)
    manager._graph = object()
    manager._ctx = SimpleNamespace(workspace_path=Path("."), running_work=RunningWork())

    async def inner(_msg: UnifiedMessage, **_: Any) -> None:
        pass

    async def answerable(_msg: UnifiedMessage) -> bool:
        return True  # young, and Hiro is ready

    manager._handle_inner = inner  # type: ignore[method-assign]
    manager._answerable = answerable  # type: ignore[method-assign]
    manager._turns = am.OneAtATime()
    msg = _whatsapp("201000000002", "what's for dinner?")
    msg.routing.metadata["person_name"] = "Mona"
    asyncio.run(manager.handle(msg))
    assert named == [("core.chat_turn", 'Mona: "what\'s for dinner?"')]


def test_a_dropped_message_says_why_once_at_info(family: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    from hirocli.runtime import inbound_pipeline

    lines: list[tuple[str, str, dict[str, Any]]] = []

    class _Log:
        def info(self, text: str, **fields: Any) -> None:
            lines.append(("info", text, fields))

        def warning(self, text: str, **fields: Any) -> None:
            lines.append(("warning", text, fields))

        def error(self, text: str, **fields: Any) -> None:
            lines.append(("error", text, fields))

        def fineinfo(self, text: str, **fields: Any) -> None:
            pass

    monkeypatch.setattr(inbound_pipeline, "log", _Log())
    _receive(family.path, _whatsapp("209999999999"))
    assert [(level, "nobody in the family list" in text) for level, text, _ in lines] == [("info", True)]
    assert lines[0][2]["channel"] == "whatsapp"


# -- what the build could not show in env1 ---------------------------------------------------------------------------


def _attachment(path: Path, channel_id: int, user_id: int, external_id: str, blob: str) -> None:
    from hirocli.domain.message_attachments import insert_attachment
    from hirocli.domain.message_store import _sync_save

    pk = _sync_save(path, external_id=external_id, channel_id=channel_id, user_id=user_id, sender_type="user",
                    sender_id="x", content_type="audio", body="", metadata={}, created_at=None)
    media = f"media/{external_id}.ogg"
    (path / "data" / "media").mkdir(parents=True, exist_ok=True)
    (path / "data" / media).write_bytes(b"same bytes")
    insert_attachment(path, message_pk=pk, slot_index=0, content_type="audio", blob_id=blob, media_type="audio/ogg",
                      size=10, media_path=media)


def test_another_persons_file_answers_as_not_found_by_ref_and_by_blob(family: SimpleNamespace) -> None:
    from hirocli.domain.files_resolver import resolve_blob_id_with_kind, resolve_ref

    owner_user = chat_user_id(family.path, family.misho.person_id, owner=True)
    _receive(family.path, _whatsapp(family.mona.whatsapp))
    mona_user = chat_user_id(family.path, family.mona.person_id, owner=False)
    owners, monas = (c.id for c in sorted(_list_channels(family.path), key=lambda c: c.user_id))
    blob = "sha256:" + "a" * 64
    _attachment(family.path, owners, owner_user, "m-owner", blob)  # the same bytes in both conversations
    _attachment(family.path, monas, mona_user, "m-mona", blob)
    with pytest.raises(FileNotFoundError):
        resolve_ref(family.path, "message_attachment:m-owner:0", requesting_device_id="dev-mona")
    resolve_ref(family.path, "message_attachment:m-mona:0", requesting_device_id="dev-mona")
    *_, detail = resolve_blob_id_with_kind(family.path, blob, requesting_device_id="dev-mona")
    assert detail["message_external_id"] == "m-mona"  # her own row, though the owner's is older
    *_, detail = resolve_blob_id_with_kind(family.path, blob, requesting_device_id="dev-misho")
    assert detail["message_external_id"] == "m-owner"


def test_every_reply_frame_names_its_conversation(family: SimpleNamespace) -> None:
    from hirocli.runtime.envelope_factory import EnvelopeFactory
    from hirocli.runtime.graph_event_subscriber import _build_reply_envelope, _build_voiced_envelope

    inbound = _receive(family.path, _from_device("dev-mona", 1)).ran  # not hers: refused
    assert inbound == []
    inbound = _receive(family.path, _whatsapp(family.mona.whatsapp)).ran[0]
    frames = [
        _build_reply_envelope(inbound, "hello", "r1"),
        _build_voiced_envelope(inbound=inbound, reply_id="r1", audio_b64="", media_type="audio/ogg", duration_ms=0,
                               pieces=[], attachment_data={}),
        EnvelopeFactory.transcript_event(inbound, "hi"),
        EnvelopeFactory.user_message_mirror(inbound),
    ]
    assert all(f.routing.metadata.get("chat_channel_id") for f in frames)


def test_with_none_known_on_a_reply_goes_to_every_device_of_the_person(family: SimpleNamespace) -> None:
    targeting = DeviceTargeting(family.path)  # a core just restarted: the gateway announced nobody yet
    assert targeting.for_person(family.mona.person_id) == ["dev-mona"]
    targeting.connected("dev-misho")
    assert targeting.for_person(family.mona.person_id) == ["dev-mona"]
    assert targeting.for_person(family.misho.person_id) == ["dev-misho"]


def test_each_turn_is_offered_the_tools_its_writer_may_use(family: SimpleNamespace) -> None:
    """Permissions phase 4 lifts phase 3's rule (only the owner's turns use tools): a turn acts for its writer, and is
    offered the tools their rights reach."""
    from hirocli.tools import all_tools
    from hirocli.tools.registry import ToolRegistry

    registry = ToolRegistry()
    registry.register_all(all_tools())
    owner = _receive(family.path, _whatsapp(family.misho.whatsapp)).ran[0]
    mona = _receive(family.path, _whatsapp(family.mona.whatsapp)).ran[0]
    owner_user = get_default_user_id(family.path)
    mona_user = chat_user_id(family.path, family.mona.person_id, owner=False)
    as_owner = am.acting_for_turn(family.path, owner.routing.metadata, owner_user)
    as_mona = am.acting_for_turn(family.path, mona.routing.metadata, mona_user)
    assert as_mona.person_id == family.mona.person_id and not as_mona.owner and as_owner.owner
    every = {t.name for t in registry.hiro_tools()}
    assert set(am.tools_offered(registry, as_owner, tools_enabled=True)) == every
    mona_tools = set(am.tools_offered(registry, as_mona, tools_enabled=True))
    # the tools which talking to Hiro reaches
    assert mona_tools == {"extension_state", "skill_leave", "skill_read", "look_up", "web_search",
                          "web_open"}


def test_a_change_to_people_or_roles_pushes_the_list_again(family: SimpleNamespace) -> None:
    from hirocli.domain.events import DomainEvent, DomainEventType
    from hirocli.runtime.infra_event_handlers import InfraEventHandlers

    pushed: list[str] = []

    class _Extensions:
        def get_connected_channels(self) -> list[str]:
            return ["devices", "whatsapp"]

        async def push_config(self, name: str) -> None:
            pushed.append(name)

    handlers = InfraEventHandlers(SimpleNamespace(workspace_path=family.path))  # type: ignore[arg-type]
    handlers._extensions = _Extensions()  # type: ignore[assignment]
    asyncio.run(handlers._on_people_changed(DomainEvent(DomainEventType.PEOPLE_CHANGED, family.path, {})))
    asyncio.run(handlers._on_people_changed(DomainEvent(DomainEventType.PEOPLE_CHANGED, family.path / "x", {})))
    assert pushed == ["whatsapp"]  # the chat channel, once: never the devices channel, nor another workspace's
