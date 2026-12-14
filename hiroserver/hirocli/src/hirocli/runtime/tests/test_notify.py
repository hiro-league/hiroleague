"""Phase 5: notify (Hiro tells people something) and the extension_state agent tool.

notify against a fake extension manager and agent: exact text goes as given, style
"character" goes as the character wrote it, the owner's copy lands in the owner's
conversation and Hiro's thread, and one person failing doesn't stop the others.
extension_state against a fake ExtensionManager.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from hiro_channel_sdk import ExtensionRequestError
from hirocli.runtime.agent_manager import Written
from hirocli.domain.channel_config import ChannelConfig, save_channel_config
from hirocli.domain.conversation_channel import resolve_default_channel
from hirocli.domain.message_store import list_messages
from hirocli.domain.people import add_person, find_by_number
from hirocli.runtime.extension_manager import ChannelCallError
from hirocli.runtime.notify import handle_notify
from hirocli.runtime.request_handler import RequestRefused
from hirocli.tools.extension_state import ExtensionStateTool
from hirocli.runtime.tests.send_lines import Channels, Taking, with_send_lines

OWNER = "201001234569"
SARA = "201112223334"


class FakeChannels(Taking):
    def __init__(self, fail_for: set[str] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_for = fail_for or set()

    async def call_channel(self, channel: str, name: str, params: dict[str, Any], *, timeout: float) -> Any:
        assert (channel, name) == ("whatsapp", "send")
        self.calls.append(params)
        if params["to"] in self.fail_for:
            raise ChannelCallError("WhatsApp refused the number", "whatsapp_failed")
        return {"sent": True}

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return {}  # no app connected: logs name the asker by its id


class FakeAgent:
    def __init__(self, fail: bool = False) -> None:
        self.added: list[str] = []
        self.asked: list[tuple[int | None, str]] = []
        self.fail = fail

    async def add_sent_message(self, chat_channel_id: int, text: str) -> bool:
        self.added.append(text)
        return True

    async def write_as_character(self, chat_channel_id: int | None, instruction: str, *, plain_ending: str = "",
                                 feels: bool = False) -> Written:
        self.asked.append((chat_channel_id, instruction))
        if self.fail:
            raise RuntimeError("no chat model set")
        return Written("Hey! Joe's home safe 🙂", "Hiro")


def _ctx(workspace: Path, channels: FakeChannels | None, agent: FakeAgent | None = None) -> SimpleNamespace:
    server_ctx = SimpleNamespace(workspace_path=workspace, agent_manager=agent, extension_manager=channels,
                                 channel_status={})
    # No channels: WhatsApp isn't running (its send line finds it away)
    with_send_lines(server_ctx, channels if channels is not None else Channels(connected=False))
    server_ctx.extension_manager = channels
    return SimpleNamespace(server_ctx=server_ctx, msg=SimpleNamespace(routing=SimpleNamespace(sender_id="ext-home")),
                           workspace_path=workspace)


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    save_channel_config(tmp_path, ChannelConfig(name="whatsapp", config={}))
    # The owner's number is theirs on People (Permissions phase 3)
    add_person(tmp_path, name="Michel", role_ids=["owner"], whatsapp=f"+{OWNER}")
    return tmp_path


def _bodies(workspace: Path) -> list[str]:
    rows = asyncio.run(list_messages(workspace, int(resolve_default_channel(workspace).id)))
    return [row["body"] for row in rows]


def _params(workspace: Path, style: str = "exact", *people: tuple[str, str]) -> dict[str, Any]:
    """Phase 6: recipients are people in the family list (added here), not names and numbers."""
    to = [
        # The owner is in the list already, with their number (the fixture)
        {"person": (find_by_number(workspace, num) or add_person(workspace, name=n, role_id="adult", whatsapp=num)).person_id}
        for n, num in (people or (("Sara", SARA),))
    ]
    return {"to": to, "medium": "whatsapp", "text": "Joe just got home", "style": style}


def test_exact_goes_as_given_and_each_persons_copy_is_kept_in_their_conversation(workspace: Path) -> None:
    channels, agent = FakeChannels(), FakeAgent()
    params = _params(workspace, "exact", ("Sara", SARA), ("Michel", f"+{OWNER}"))
    answer = asyncio.run(handle_notify(params, _ctx(workspace, channels, agent)))
    assert [c["text"] for c in channels.calls] == ["Joe just got home", "Joe just got home"]
    assert [c["to"] for c in channels.calls] == [SARA, OWNER]
    assert [r["sent"] for r in answer["results"]] == [True, True]
    assert agent.asked == []
    assert _bodies(workspace) == ["Joe just got home"]  # the owner's; Sara's is in her own conversation
    assert agent.added == []  # Hiro's next turn reads it from the chat (Ground B, phase 8)


def test_character_writes_it_in_the_owners_conversation_character(workspace: Path) -> None:
    channels, agent = FakeChannels(), FakeAgent()
    asyncio.run(handle_notify(_params(workspace, "character", ("Michel", OWNER)), _ctx(workspace, channels, agent)))
    channel_id, instruction = agent.asked[0]
    assert channel_id == int(resolve_default_channel(workspace).id)
    assert "Joe just got home" in instruction and "Michel" in instruction
    assert channels.calls[0]["text"] == "Hey! Joe's home safe 🙂"
    assert _bodies(workspace) == ["Hey! Joe's home safe 🙂"]


def test_someone_without_a_conversation_gets_their_own_with_its_character(workspace: Path) -> None:
    agent = FakeAgent()
    asyncio.run(handle_notify(_params(workspace, "character"), _ctx(workspace, FakeChannels(), agent)))
    # Sara's own General conversation is made for the message, and its character writes it
    assert agent.asked[0][0] is not None and agent.asked[0][0] != int(resolve_default_channel(workspace).id)


def test_one_failing_doesnt_stop_the_others(workspace: Path) -> None:
    channels = FakeChannels(fail_for={SARA})
    answer = asyncio.run(handle_notify(_params(workspace, "exact", ("Sara", SARA), ("Michel", OWNER)), _ctx(workspace, channels, FakeAgent())))
    sara, michel = answer["results"]
    assert sara["sent"] is False and "refused" in sara["error"]
    assert michel["sent"] is True


def test_the_character_failing_is_a_failed_send_not_a_crash(workspace: Path) -> None:
    channels = FakeChannels()
    answer = asyncio.run(handle_notify(_params(workspace, "character"), _ctx(workspace, channels, FakeAgent(fail=True))))
    assert answer["results"][0]["sent"] is False
    assert "couldn't write" in answer["results"][0]["error"]
    assert channels.calls == []


def test_whatsapp_not_running_is_said_per_person(workspace: Path) -> None:
    params = _params(workspace)
    answer = asyncio.run(handle_notify(params, _ctx(workspace, None, FakeAgent())))
    assert answer["results"][0] == {"person": params["to"][0]["person"], "name": "Sara", "sent": False,
                                    "error": "WhatsApp isn't running in HiroLeague"}


def test_someone_without_a_number_is_said_per_person(workspace: Path, caplog: pytest.LogCaptureFixture) -> None:
    channels = FakeChannels()
    nour = add_person(workspace, name="Nour", role_id="kid").person_id
    caplog.set_level(logging.WARNING)
    answer = asyncio.run(handle_notify({"to": [{"person": nour}], "text": "x"}, _ctx(workspace, channels, FakeAgent())))
    assert answer["results"][0] == {"person": nour, "name": "Nour", "sent": False,
                                    "error": "Nour has no WhatsApp number"}
    assert channels.calls == []
    [line] = [r for r in caplog.records if "Notify not sent" in r.getMessage()]
    assert line.levelno == logging.WARNING and "Nour" in line.getMessage()


def test_hiro_calls_them_by_their_nickname(workspace: Path) -> None:
    agent = FakeAgent()
    yoyo = add_person(workspace, name="Youssef", calls_them="Yoyo", role_id="kid", whatsapp=SARA).person_id
    asyncio.run(handle_notify({"to": [{"person": yoyo}], "text": "x", "style": "character"},
                              _ctx(workspace, FakeChannels(), agent)))
    assert "Yoyo" in agent.asked[0][1]


@pytest.mark.parametrize(
    "params",
    [
        {"to": [], "text": "x"},
        {"to": [{"name": "Sara", "number": SARA}], "text": "x"},
        {"to": [{"person": "nobody"}], "text": "x"},
        {"to": [{"person": "SARA"}], "text": "  "},
        {"to": [{"person": "SARA"}], "text": "x", "style": "loud"},
        {"to": [{"person": "SARA"}], "text": "x", "medium": "sms"},
        {"to": [{"person": "SARA"} for i in range(11)], "text": "x"},
    ],
)
def test_bad_requests_are_refused_before_anything_is_sent(workspace: Path, params: dict[str, Any]) -> None:
    channels = FakeChannels()
    sara = add_person(workspace, name="Sara", role_id="adult", whatsapp=SARA).person_id
    params = {**params, "to": [{"person": sara} if item.get("person") == "SARA" else item for item in params["to"]]}
    with pytest.raises(RequestRefused) as refused:
        asyncio.run(handle_notify(params, _ctx(workspace, channels, FakeAgent())))
    assert refused.value.code == "invalid_params"
    assert channels.calls == []


# --- extension_state -------------------------------------------------------------------------------


class FakeExtensions:
    def __init__(self, live: dict[str, dict[str, Any]], fail: set[str] | None = None) -> None:
        self.live, self.fail, self.asked = live, fail or set(), []

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return self.live

    async def request(self, extension_id: str, method: str, params: Any = None, *, timeout: float) -> dict[str, Any]:
        self.asked.append((extension_id, method))
        self.params = params
        if extension_id in self.fail:
            raise ExtensionRequestError("timeout", "no answer to extension.state in 15s")
        return {"state": {"people": [{"name": "Joe", "presence": "home", "room": "Kitchen"}]}}


@pytest.fixture(autouse=True)
def _every_app_tells_hiro(monkeypatch: pytest.MonkeyPatch) -> None:
    """Permissions phase 8: these tests are about what Hiro reads, not about approvals (tested below)."""
    monkeypatch.setattr("hirocli.tools.extension_state._approved_to_tell",
                        lambda _w, live, _acting: dict.fromkeys(live, "Who is home"))


def _tool(extensions: FakeExtensions | None) -> ExtensionStateTool:
    tool = ExtensionStateTool()
    tool.attach_runtime(SimpleNamespace(comm_manager=SimpleNamespace(ctx=SimpleNamespace(extension_manager=extensions))))
    return tool


HOME = {"name": "home", "info": {"description": "HomeHiro"}}


def test_extension_state_hands_each_extensions_state_over_as_it_is() -> None:
    extensions = FakeExtensions({"ext-1": HOME})
    result = asyncio.run(_tool(extensions).execute_async())
    assert extensions.asked == [("ext-1", "extension.state")]
    assert result.extensions == [{"extension": "home", "description": '"Who is home"',  # the approved line
                                  "state": {"people": [{"name": "Joe", "presence": "home", "room": "Kitchen"}]}}]


def test_extension_state_says_when_nothing_answers() -> None:
    assert asyncio.run(_tool(FakeExtensions({})).execute_async()).note == "No extension is connected now"
    assert "named 'garden'" in asyncio.run(_tool(FakeExtensions({"ext-1": HOME})).execute_async("garden")).note
    failed = asyncio.run(_tool(FakeExtensions({"ext-1": HOME}, fail={"ext-1"})).execute_async())
    assert failed.extensions == [{"extension": "home", "error": "home didn't answer: no answer to extension.state in 15s"}]


def test_extension_state_asks_for_the_person_chatting_when_the_core_knows_them() -> None:
    """Unified communication, phase 3: the app answers by that person's rights; no person = the core asks for itself."""
    from hiro_channel_sdk.constants import FOR_PERSON

    from hirocli.services.ai_ask.gate import usage_person

    extensions = FakeExtensions({"ext-1": HOME})
    asyncio.run(_tool(extensions).execute_async())
    assert extensions.params == {}

    async def in_a_turn_of(person: str) -> None:
        token = usage_person.set(person)
        try:
            await _tool(extensions).execute_async()
        finally:
            usage_person.reset(token)

    asyncio.run(in_a_turn_of("cp-kid"))
    assert extensions.params == {FOR_PERSON: "cp-kid"}
    asyncio.run(in_a_turn_of(""))  # a sender the core doesn't know (a phone today)
    assert extensions.params == {}


def test_the_person_chatting_reaches_the_tool_the_way_hiros_agent_runs_it() -> None:
    """Through the LangChain adapter Hiro's graph calls, as a chat turn does: the turn's person is still known there,
    and a Kid who may talk may ask the home, which answers by the Kid's rights (Permissions phase 4)."""
    from pathlib import Path

    from hiro_channel_sdk.constants import FOR_PERSON

    from hirocli.services.ai_ask.gate import usage_person
    from hirocli.tools.langchain_adapter import to_langchain
    from hirocli.tools.rights import Acting, acting_as

    extensions = FakeExtensions({"ext-1": HOME})
    kid = Acting(person_id="cp-kid", name="Mark", user_id=2, owner=False, workspace_path=Path("."),
                 roles={"kid": ["assistant.talk"]})

    async def turn() -> None:
        token = usage_person.set("cp-kid")
        try:
            with acting_as(kid):
                await to_langchain(_tool(extensions)).ainvoke({})
        finally:
            usage_person.reset(token)

    asyncio.run(turn())
    assert extensions.params == {FOR_PERSON: "cp-kid"}
