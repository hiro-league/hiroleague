"""What a turn is shown of the skills, and the one tool that reads one (Hiro Row 1 - Mind B, phase 5).

- Every turn shows one line per skill, with its status for the turn's person and character.
- Hiro reads a skill's text with ``skill_read``; from the next turn on the text is in every turn, until Hiro puts the
  skill down (the tool naming no skill) or the conversation goes quiet.
- The tool only reads: it keeps nothing, and the conversation's own tool record says which skill is in use.
- Hiro's tools are the same in every turn: ``skill_read`` is offered with tools on or off, a skill in use or not.
- With memory off, a turn shows no skill.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import timedelta
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_iso, utc_now
from langchain_core.messages import AIMessage

from hirocli.domain import skill_records
from hirocli.domain.conversation_channel import person_conversation
from hirocli.domain.data_store import chat_user_id, data_db_path
from hirocli.domain.message_store import patch_message_metadata, persist_inbound
from hirocli.domain.people import add_person
from hirocli.runtime.agent_graph import ChatAgentGraph
from hirocli.runtime.agent_graph.config import ChatGraphConfig
from hirocli.runtime.agent_graph.events import GRAPH_TOOL_COMPLETED
from hirocli.runtime.agent_graph.graph_kit import tool_args_one_line
from hirocli.runtime.agent_graph.nodes.context import ContextNodes
from hirocli.runtime.agent_graph.nodes.llm import LLMNodes
from hirocli.runtime.agent_manager import tools_offered
from hirocli.runtime.graph_event_subscriber import GraphEventSubscriber
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.runtime.tests.graph_fakes import FakeMemory, make_agent_services, make_inbound_envelope, run_graph
from hirocli.services.skills import registry
from hirocli.tools import all_tools, rights
from hirocli.tools.langchain_adapter import to_langchain
from hirocli.tools.registry import ToolRegistry
from hirocli.tools.rights import Acting
from hirocli.tools.skills import SkillReadTool
from hiro_memory.testing import ScriptedChatModel, ai_text, ai_tool_call

ABOUT_YOU = (
    "name: About you\nwhen: you want to know the person better\nstatus: asked\n\n"
    "Ask the one thing a friend would be curious about next."
)
WIND_DOWN = "name: Evening wind-down\nwhen: it is late and the person is still up\n\nKeep it short and calm."


def _open_count(standing: registry.Standing) -> str:
    still = sum(1 for e in standing.record if e.open)
    return f"{still} question(s) open." if still else "Nothing asked yet."


@pytest.fixture
def house(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A workspace with two skills of its own, no built-in one, and a status for About you."""
    monkeypatch.setattr(registry, "BUILT_IN_DIR", tmp_path / "no-built-in")
    monkeypatch.setattr(registry, "_STATUS", {"asked": _open_count})
    for skill_id, text in (("about_you", ABOUT_YOU), ("wind_down", WIND_DOWN)):
        (registry.house_dir(tmp_path) / skill_id).mkdir(parents=True)
        (registry.house_dir(tmp_path) / skill_id / registry.SKILL_FILE).write_text(text, encoding="utf-8")
    return tmp_path


def _michel(house: Path) -> tuple[int, int]:
    """Michel's chat user and his conversation with Hiro."""
    person = add_person(house, name="Michel", role_ids=["owner"])
    user_id = chat_user_id(house, person.person_id, owner=True)
    return user_id, int(person_conversation(house, user_id).id)


def _message(conversation_id: int, msg_id: str) -> UnifiedMessage:
    return UnifiedMessage(
        routing=MessageRouting(id=msg_id, channel="devices", direction="inbound", sender_id="phone-1",
                               metadata={"chat_channel_id": str(conversation_id)}),
        content=[ContentItem(content_type="text", body="hello")],
    )


def _says(house: Path, conversation_id: int, msg_id: str, *calls: dict[str, Any], minutes_ago: int = 0) -> None:
    """A message of the person's in the chat, with the tool calls its turn kept on it."""
    pk = asyncio.run(persist_inbound(house, _message(conversation_id, msg_id)))
    asyncio.run(patch_message_metadata(house, pk, {"agent": {"status": "completed", "tools": list(calls)}}))
    if minutes_ago:
        with opened(data_db_path(house)) as conn:
            conn.execute("UPDATE messages SET created_at = ? WHERE id = ?",
                         (utc_iso(utc_now() - timedelta(minutes=minutes_ago)), pk))
            conn.commit()


def _read(skill: str | None, status: str = "completed") -> dict[str, Any]:
    args = {} if skill is None else {"skill": skill}
    return {"id": f"c-{skill}", "name": "skill_read", "status": status, "args": tool_args_one_line(args)}


def _shown(house: Path, user_id: int, conversation_id: int, current: str,
           prefs: WorkspacePreferencesRuntime | None = None) -> dict[str, Any]:
    """What the turn of the message ``current`` is shown (compose_context)."""
    context = ContextNodes(make_agent_services(house, preferences=prefs or WorkspacePreferencesRuntime(house)))
    state = {"chat_channel_id": conversation_id, "inbound_id": current, "data_user_id": user_id, "character_id": "hiro"}
    return asyncio.run(context.compose_context_node(state, lambda _e: None))


# -- the index, in every turn -----------------------------------------------------------------------------------------


def test_every_turn_shows_one_line_per_skill_with_its_status_for_the_person(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1")
    first = _shown(house, user_id, conversation_id, "m-1")
    assert "## Skills\n" in first["turn_context"]
    assert "- About you: you want to know the person better. Nothing asked yet." in first["turn_context"]
    assert "- Evening wind-down: it is late and the person is still up." in first["turn_context"]
    assert first["skill_in_use"] == "" and "## Skill in use" not in first["turn_context"]

    skill_records.start(house, user_id, "hiro", "about_you", "his age")
    skill_records.start(house, user_id, "mira", "about_you", "his work")  # another character's record: not Hiro's
    again = _shown(house, user_id, conversation_id, "m-1")["turn_context"]
    assert "- About you: you want to know the person better. 1 question(s) open." in again


def test_with_no_skill_a_turn_shows_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "BUILT_IN_DIR", tmp_path / "no-built-in")
    user_id, conversation_id = _michel(tmp_path)
    shown = _shown(tmp_path, user_id, conversation_id, "m-1")
    assert "Skills" not in shown["turn_context"] and shown["skill_in_use"] == ""


def test_with_memory_off_a_turn_shows_no_skill(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=5)
    _says(house, conversation_id, "m-2")
    prefs = WorkspacePreferencesRuntime(house)
    prefs.change(lambda p: setattr(p.memory, "enabled", False))
    shown = _shown(house, user_id, conversation_id, "m-2", prefs)
    assert "Skill" not in shown["turn_context"] and shown["skill_in_use"] == ""


# -- the skill in use, through the conversation ------------------------------------------------------------------------


def test_a_skill_hiro_read_is_in_every_turn_after_it_until_he_puts_it_down(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=30)
    _says(house, conversation_id, "m-2", minutes_ago=20)
    for current in ("m-2", "m-3"):
        if current == "m-3":
            _says(house, conversation_id, "m-3", minutes_ago=10)
        shown = _shown(house, user_id, conversation_id, current)
        assert shown["skill_in_use"] == "about_you"
        assert "## Skill in use: About you\nAsk the one thing a friend would be curious about next." in shown["turn_context"]
        assert "put it down" in shown["turn_context"]

    # the turn of m-3 put it down: the turn after it has no skill in use
    with opened(data_db_path(house)) as conn:
        pk = conn.execute("SELECT id FROM messages WHERE external_id = 'm-3'").fetchone()[0]
    asyncio.run(patch_message_metadata(house, pk, {"agent": {"status": "completed", "tools": [_read(None)]}}))
    _says(house, conversation_id, "m-4")
    after = _shown(house, user_id, conversation_id, "m-4")
    assert after["skill_in_use"] == "" and "## Skill in use" not in after["turn_context"]
    assert "- About you:" in after["turn_context"]  # its line stays


def test_the_turn_that_reads_a_skill_isnt_shown_it_yet(house: Path) -> None:
    """The reading turn gets the text as the tool's answer; the conversation's record counts from the next turn."""
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"))
    assert _shown(house, user_id, conversation_id, "m-1")["skill_in_use"] == ""


def test_a_conversation_gone_quiet_puts_the_skill_down(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=600)
    _says(house, conversation_id, "m-2")
    assert _shown(house, user_id, conversation_id, "m-2")["skill_in_use"] == ""

    # the quiet gap is memory's own setting: a longer one keeps the skill
    prefs = WorkspacePreferencesRuntime(house)
    prefs.change(lambda p: setattr(p.memory.extraction, "session_gap_minutes", 720))
    assert _shown(house, user_id, conversation_id, "m-2", prefs)["skill_in_use"] == "about_you"


def test_another_persons_conversation_has_no_skill_in_use(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=5)
    kid = add_person(house, name="Joe", role_id="kid")
    kid_user = chat_user_id(house, kid.person_id, owner=False)
    kid_conversation = int(person_conversation(house, kid_user).id)
    _says(house, kid_conversation, "k-1")
    assert _shown(house, kid_user, kid_conversation, "k-1")["skill_in_use"] == ""


# -- a whole conversation ----------------------------------------------------------------------------------------------


@dataclass
class _Ctx:
    workspace_path: Path
    device_names: Any = None


async def _turn(house: Path, user_id: int, conversation_id: int, msg_id: str, responses: list[Any]) -> dict[str, Any]:
    """One whole turn of the chat graph with a scripted model, its tool calls kept on its message as a real turn
    keeps them (the graph events' subscriber). Answers the turn's final state."""
    inbound = _message(conversation_id, msg_id)
    pk = await persist_inbound(house, inbound)
    prefs = WorkspacePreferencesRuntime(house)
    services = make_agent_services(house, preferences=prefs, memory=FakeMemory())
    compiled = ChatAgentGraph(services).build(ChatGraphConfig(
        model=ScriptedChatModel(responses=responses), tools=[to_langchain(SkillReadTool())], model_id="fake:model",
        system_prompt="You are Hiro."))
    state = {"inbound_id": msg_id, "chat_channel_id": conversation_id, "thread_id": f"t-{msg_id}",
             "character_id": "hiro", "data_user_id": user_id, "model_id": "fake:model", "request_voice_reply": False,
             "voice_input_allowed": True, "tools_enabled": False, "tools_offered": ["skill_read"],
             "knowledge_enabled": False, "inbound_envelope": make_inbound_envelope(text="hello"),
             "routing_metadata": {}, "messages": []}
    owner = Acting(person_id="p-owner", name="Michel", user_id=user_id, owner=True, workspace_path=house)
    with rights.acting_as(owner):
        result = await run_graph(compiled, state)

    async def emit(_msg: UnifiedMessage) -> None: ...

    kept = GraphEventSubscriber(ctx=_Ctx(house), emit_outbound=emit)  # type: ignore[arg-type]
    kept.begin_run(inbound, pk)
    for event in result.events:
        if event.get("event") == GRAPH_TOOL_COMPLETED:
            await kept.dispatch(inbound, GRAPH_TOOL_COMPLETED, event.get("payload") or event)
    return result.final


@pytest.mark.asyncio
async def test_in_a_conversation_hiro_reads_a_skill_keeps_it_in_use_and_puts_it_down(house: Path) -> None:
    """The phase's flow, end to end: Hiro picks a skill from its line and reads it; the next turn has its text with
    no new read; Hiro puts it down; the turn after has none."""
    user_id, conversation_id = _michel(house)

    first = await _turn(house, user_id, conversation_id, "m-1",
                        [ai_tool_call("skill_read", {"skill": "About you"}), ai_text("So, what do you do?")])
    assert "- About you: you want to know the person better." in first["turn_context"]
    assert first["skill_in_use"] == "" and first["reply_text"] == "So, what do you do?"
    read = next(m for m in first["messages"] if getattr(m, "name", "") == "skill_read")
    assert "Ask the one thing a friend would be curious about next." in str(read.content)

    second = await _turn(house, user_id, conversation_id, "m-2",
                         [ai_tool_call("skill_read", {}), ai_text("Fair enough. How was your day?")])
    assert second["skill_in_use"] == "about_you"
    assert "## Skill in use: About you\nAsk the one thing a friend would be curious about next." in second["turn_context"]

    third = await _turn(house, user_id, conversation_id, "m-3", [ai_text("Good to hear.")])
    assert third["skill_in_use"] == "" and "## Skill in use" not in third["turn_context"]
    assert "- About you:" in third["turn_context"]


# -- the tool ----------------------------------------------------------------------------------------------------------


def _nodes(house: Path) -> LLMNodes:
    registry_ = ToolRegistry()
    registry_.register_all(all_tools())
    config = ChatGraphConfig(model=ScriptedChatModel(responses=[]), tools=[to_langchain(t) for t in registry_.hiro_tools()],
                             model_id="fake:model", system_prompt="You are Hiro.")
    return LLMNodes(make_agent_services(house), config)


def _hiro_calls(house: Path, args: dict[str, Any]) -> str:
    """Hiro calls skill_read in a turn of the owner's; the tool's answer, as the model reads it (the result's own
    words, as every tool's)."""
    state = {"messages": [AIMessage(content="", tool_calls=[{"name": "skill_read", "args": args, "id": "c1"}])],
             "tools_offered": ["skill_read"], "inbound_id": "m-1", "chat_channel_id": 1}
    owner = Acting(person_id="p-owner", name="Michel", user_id=1, owner=True, workspace_path=house)
    with rights.acting_as(owner):
        out = asyncio.run(_nodes(house).tools_node(state, lambda _e: None))
    return str(json.loads(out["messages"][0].content))


def test_hiro_reads_a_skills_text_in_full(house: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="SKILLS")
    answer = _hiro_calls(house, {"skill": "about you"})
    assert "skill='About you'" in answer
    assert "text='Ask the one thing a friend would be curious about next.'" in answer
    assert "This skill is now in use" in answer
    assert any("Hiro read About you" in r.getMessage() and r.levelno == logging.INFO for r in caplog.records)


def test_naming_no_skill_puts_the_skill_down_and_says_so(house: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="SKILLS")
    for args in ({}, {"skill": ""}, {"skill": None}):
        answer = _hiro_calls(house, args)
        assert answer == "SkillReadResult(skill='', text='', note='No skill is in use now: follow the person.')"
    assert any("put the skill in use down" in r.getMessage() for r in caplog.records)


def test_a_name_that_is_no_skill_is_answered_in_words_with_the_skills_there_are(
    house: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    answer = _hiro_calls(house, {"skill": "the news"})
    assert "skill='', text=''" in answer
    assert "There is no skill named 'the news'. Your skills: About you, Evening wind-down." in answer
    # An expected miss, no problem line from the skills. Fix: the test read every area's lines, and failed when the
    # bus warned of a dropped event (the preferences' first save, after another test's loop had gone) in its worker.
    assert not [r for r in caplog.records if r.name == "SKILLS" and r.levelno >= logging.WARNING]


def test_the_tool_only_reads(house: Path) -> None:
    """It keeps nothing: no file, no row. The conversation's own tool record says which skill is in use."""
    from hirocli.domain.data_store import ensure_data_db
    from hirocli.domain.db import ensure_db

    ensure_db(house)
    ensure_data_db(house)
    WorkspacePreferencesRuntime(house)  # a new workspace's settings file is written at its first read

    def files() -> dict[str, tuple[int, int]]:
        return {str(p.relative_to(house)): (p.stat().st_size, p.stat().st_mtime_ns)
                for p in house.rglob("*") if p.is_file() and "logs" not in p.parts}

    before = files()
    assert SkillReadTool().execute(skill="About you", workspace_path=house).text
    assert SkillReadTool().execute(workspace_path=house).note
    assert files() == before


def test_with_memory_off_the_tool_has_no_skill_to_read(house: Path) -> None:
    WorkspacePreferencesRuntime(house).change(lambda p: setattr(p.memory, "enabled", False))
    answer = SkillReadTool().execute(skill="About you", workspace_path=house)
    assert answer.text == "" and answer.note == "There is no skill named 'About you'. You have no skill now."


def test_a_wakes_skill_tool_only_reads_a_named_skill(house: Path, caplog) -> None:
    # A fix: wakes on Claude called skill_read with no skill again and again (a put-down's answer says nothing to
    # a turn nobody wrote to), a whole AI call each time. A wake's form of the tool needs the name
    from hirocli.tools.skills import WakeSkillReadTool

    caplog.set_level(logging.INFO, logger="SKILLS")
    wake = WakeSkillReadTool()
    assert wake.name == SkillReadTool.name and wake.right == SkillReadTool.right
    assert wake.params["skill"].required and "put down" not in wake.description
    lc = to_langchain(wake)
    assert lc.args_schema.model_json_schema()["required"] == ["skill"]  # the model can't call it with no skill

    assert wake.execute(skill="About you", workspace_path=house).text == SkillReadTool().execute(
        skill="About you", workspace_path=house).text
    empty = wake.execute(skill=" ", workspace_path=house)
    assert empty.text == "" and "write your answer" in empty.note and "follow the person" not in empty.note
    assert any("a wake asked for no skill" in r.getMessage() for r in caplog.records)
    assert not any("put the skill in use down" in r.getMessage() for r in caplog.records)
    # Hiro's tools, which a chat is offered, hold the one that can put a skill down, never the wake's
    assert [type(t) for t in all_tools() if t.name == "skill_read"] == [SkillReadTool]


def test_the_initiation_turn_is_handed_the_wakes_skill_tool(house: Path) -> None:
    from types import SimpleNamespace

    from hirocli.runtime import agent_manager as am
    from hirocli.tools.langchain_adapter import HIRO_TOOL
    from hirocli.tools.skills import WakeSkillReadTool

    registry_ = ToolRegistry()
    registry_.register_all(all_tools())
    mgr = am.AgentManager(SimpleNamespace(workspace_path=house, preferences=None),
                          SimpleNamespace(graph_subscriber=None, enqueue_outbound=None))
    mgr._tool_registry = registry_
    (tool,) = mgr._wake_tools()
    assert tool.name == "skill_read" and isinstance(tool.metadata[HIRO_TOOL], WakeSkillReadTool)
    mgr._tool_registry = None
    assert mgr._wake_tools() == []


# -- Hiro's tools are the same in every turn --------------------------------------------------------------------------


def test_hiros_tools_are_the_same_in_every_turn_a_skill_in_use_or_not(house: Path) -> None:
    registry_ = ToolRegistry()
    registry_.register_all(all_tools())
    owner = Acting(person_id="p-owner", name="Michel", user_id=1, owner=True, workspace_path=house)
    on, off = tools_offered(registry_, owner, tools_enabled=True), tools_offered(registry_, owner, tools_enabled=False)
    assert on == off and "skill_read" in on and on == sorted(on)
    # the model is bound to the same tools, in the same order, whatever the conversation has in use
    nodes = _nodes(house)
    assert nodes.bound_for(on) is nodes.bound_for(list(reversed(on)))
    assert SkillReadTool().in_instructions == "" and asyncio.run(SkillReadTool().turn_description()) is None
