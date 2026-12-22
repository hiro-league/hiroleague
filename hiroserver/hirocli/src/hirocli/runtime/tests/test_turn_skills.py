"""What a turn is shown of the skills, and the one tool that reads one (Hiro Row 1 - Mind B, phases 5 and 12).

- Every turn shows the skills list: one row per skill, with its status for the turn's person and character and its
  last use with them.
- Hiro reads a skill's text with ``skill_read``; it answers in plain text. The skill is then loaded for the rest of
  the conversation: a second read, in the same turn or a later one, answers that it is already loaded.
- The turn's end marks its person's message with the skills it loaded; the conversation's next turns have them
  loaded, until the conversation goes quiet.
- The history shows a loaded skill's text once, inside Hiro's message where it was read, and keeps that exchange
  however old until the conversation ends. Other tools keep their short line.
- Hiro's tools are the same in every turn, and a wake is offered the same ``skill_read``.
- With memory off, a turn shows no skill.
- A reply whose conversation has a skill loaded reads, under "## Replying", the rule that names the skill in use; a
  reply with none loaded doesn't.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_iso, utc_now
from langchain_core.messages import AIMessage, HumanMessage

from hirocli.domain import skill_records
from hirocli.domain.conversation_channel import person_conversation
from hirocli.domain.data_store import chat_user_id, data_db_path
from hirocli.domain.message_store import _sync_save, list_messages, patch_message_metadata, persist_inbound
from hirocli.domain.people import add_person
from hirocli.domain.said import SAID_KEY, STARTED
from hirocli.runtime.agent_graph import ChatAgentGraph, chat_history
from hirocli.runtime.agent_graph.config import ChatGraphConfig
from hirocli.runtime.agent_graph.context_assembly import skill_in_use_rule, with_skill_in_use
from hirocli.runtime.agent_graph.events import GRAPH_TOOL_COMPLETED
from hirocli.runtime.agent_graph.graph_kit import tool_args_one_line
from hirocli.runtime.agent_graph.nodes.context import ContextNodes
from hirocli.runtime.agent_graph.nodes.llm import LLMNodes
from hirocli.runtime.agent_manager import tools_offered
from hirocli.runtime.chat_writer import PERSON_NAME_METADATA_KEY
from hirocli.runtime.graph_event_subscriber import GraphEventSubscriber
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.runtime.tests.graph_fakes import FakeMemory, make_agent_services, make_inbound_envelope, run_graph
from hirocli.services.skills import loaded, registry
from hirocli.services.skills.loaded import MARK_KEY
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
ABOUT_YOU_TEXT = "Ask the one thing a friend would be curious about next."
# The approved answers and lines (the design doc's "Draft prompts", approved December 12)
FIRST_READ = f"Skill: About you. It stays with you for the rest of this conversation.\n\n{ABOUT_YOU_TEXT}"
ALREADY_LOADED = ("About you is already loaded in this conversation: its text is earlier in the conversation, where it "
                  "was read.")
LOADED_HERE = (f'[I read my skill "About you" here. It stays with me for the rest of this conversation. Its text:]\n'
               f"{ABOUT_YOU_TEXT}\n[The skill's text ends here.]")
QUIET = timedelta(minutes=120)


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


def _ago(minutes: float) -> str:
    return utc_iso(utc_now() - timedelta(minutes=minutes))


def _says(house: Path, conversation_id: int, msg_id: str, *calls: dict[str, Any], minutes_ago: float = 0,
          marked: tuple[str, ...] = ()) -> None:
    """A message of the person's in the chat, with the tool calls its turn kept on it and the skills it loaded."""
    pk = asyncio.run(persist_inbound(house, _message(conversation_id, msg_id)))
    meta: dict[str, Any] = {"agent": {"status": "completed", "tools": list(calls)}}
    if marked:
        meta[MARK_KEY] = list(marked)
    asyncio.run(patch_message_metadata(house, pk, meta))
    if minutes_ago:
        with opened(data_db_path(house)) as conn:
            conn.execute("UPDATE messages SET created_at = ? WHERE id = ?", (_ago(minutes_ago), pk))
            conn.commit()


def _replies(house: Path, conversation_id: int, msg_id: str, words: str, *, minutes_ago: float = 0) -> None:
    """Hiro's reply to the message ``msg_id``, as the one way to speak keeps it."""
    _sync_save(house, external_id=f"r-{msg_id}", channel_id=conversation_id, user_id=None, sender_type="agent",
               sender_id="hiro", content_type="text", body=words,
               metadata={SAID_KEY: {"kind": "reply", "by": "turn"}, "in_reply_to": msg_id},
               created_at=_ago(minutes_ago - 0.1 if minutes_ago else 0))


def _started(house: Path, conversation_id: int, words: str, skill: str, *, minutes_ago: float) -> None:
    """A message Hiro wrote first, with the wake's stamp naming the skill it spoke with."""
    _sync_save(house, external_id=f"start-{minutes_ago}", channel_id=conversation_id, user_id=None,
               sender_type="agent", sender_id="hiro", content_type="text", body=words,
               metadata={SAID_KEY: {"kind": STARTED.name, "by": "hiro", "stamp": {"skill": skill, "intent": "x"}}},
               created_at=_ago(minutes_ago))


def _read(skill: str | None, status: str = "completed") -> dict[str, Any]:
    args = {} if skill is None else {"skill": skill}
    return {"id": f"c-{skill}", "name": "skill_read", "status": status, "args": tool_args_one_line(args),
            "result": FIRST_READ}


def _shown(house: Path, user_id: int, conversation_id: int, current: str,
           prefs: WorkspacePreferencesRuntime | None = None, name: str = "") -> dict[str, Any]:
    """What the turn of the message ``current`` is shown (compose_context)."""
    context = ContextNodes(make_agent_services(house, preferences=prefs or WorkspacePreferencesRuntime(house)))
    state = {"chat_channel_id": conversation_id, "inbound_id": current, "data_user_id": user_id, "character_id": "hiro",
             "routing_metadata": {PERSON_NAME_METADATA_KEY: name}}
    return asyncio.run(context.compose_context_node(state, lambda _e: None))


# -- the skills list, in every turn -------------------------------------------------------------------------------------


def test_every_turn_shows_the_skills_list_with_each_status_and_last_use(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1")
    first = _shown(house, user_id, conversation_id, "m-1")["turn_context_after"]
    assert (
        "## Skills\n\nThis is a list of skills to help you in the conversation with the person. Read a skill with "
        "`skill_read` before you use it: it stays with you for the rest of the conversation.\n\n"
        "| Skill | When it applies | Status | Last used |\n|---|---|---|---|\n"
        "| About you | you want to know the person better | Nothing asked yet. | not yet |\n"
        "| Evening wind-down | it is late and the person is still up |  | not yet |"
    ) in first
    assert "## Skill in use" not in first

    skill_records.start(house, user_id, "hiro", "about_you", "his age")
    skill_records.start(house, user_id, "mira", "about_you", "his work")  # another character's record: not Hiro's
    again = _shown(house, user_id, conversation_id, "m-1")["turn_context_after"]
    assert "| About you | you want to know the person better | 1 question(s) open. | not yet |" in again


def test_a_skills_last_use_comes_from_the_marks_and_the_starts_beyond_the_conversation(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    day = (utc_now() - timedelta(days=3)).astimezone()
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=3 * 1440, marked=("about_you",))
    _started(house, conversation_id, "Late again?", "wind_down", minutes_ago=4 * 1440)
    _says(house, conversation_id, "m-2")
    shown = _shown(house, user_id, conversation_id, "m-2")["turn_context_after"]
    assert f"| About you | you want to know the person better | Nothing asked yet. | {day.strftime('%b')} {day.day}, " \
           "in a reply |" in shown
    assert "| Evening wind-down | it is late and the person is still up |  | " in shown
    assert "in a conversation you started |" in shown


def test_with_no_skill_a_turn_shows_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "BUILT_IN_DIR", tmp_path / "no-built-in")
    user_id, conversation_id = _michel(tmp_path)
    shown = _shown(tmp_path, user_id, conversation_id, "m-1")
    assert "Skills" not in shown["turn_context_after"] and shown["skills_loaded"] == []


def test_with_memory_off_a_turn_shows_no_skill(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=5, marked=("about_you",))
    _says(house, conversation_id, "m-2")
    prefs = WorkspacePreferencesRuntime(house)
    prefs.change(lambda p: setattr(p.memory, "enabled", False))
    shown = _shown(house, user_id, conversation_id, "m-2", prefs)
    assert "Skill" not in shown["turn_context_after"] and shown["skills_loaded"] == []


# -- the skills a conversation loaded ----------------------------------------------------------------------------------


def test_a_skill_a_turn_loaded_is_the_conversations_until_it_goes_quiet(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=600, marked=("about_you",))
    _says(house, conversation_id, "m-2")
    assert _shown(house, user_id, conversation_id, "m-2")["skills_loaded"] == []

    # the quiet gap is memory's own setting: a longer one keeps the conversation, and the skill with it
    prefs = WorkspacePreferencesRuntime(house)
    prefs.change(lambda p: setattr(p.memory.extraction, "session_gap_minutes", 720))
    shown = _shown(house, user_id, conversation_id, "m-2", prefs)
    assert shown["skills_loaded"] == ["about_you"] and "## Skill in use" not in shown["turn_context_after"]


def test_the_turns_context_hands_the_conversations_set_to_the_running_turn(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=5, marked=("about_you",))
    _says(house, conversation_id, "m-2")
    with loaded.turn_loads() as turn:
        _shown(house, user_id, conversation_id, "m-2")
    assert turn.before == {"about_you"} and turn.read == []


def test_another_persons_conversation_has_no_skill_loaded(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=5, marked=("about_you",))
    kid = add_person(house, name="Joe", role_id="kid")
    kid_user = chat_user_id(house, kid.person_id, owner=False)
    kid_conversation = int(person_conversation(house, kid_user).id)
    _says(house, kid_conversation, "k-1")
    shown = _shown(house, kid_user, kid_conversation, "k-1")
    assert shown["skills_loaded"] == [] and "| About you | you want to know the person better | Nothing asked yet. " \
                                              "| not yet |" in shown["turn_context_after"]


def test_a_turns_end_marks_its_message_with_the_skills_it_loaded(house: Path) -> None:
    from types import SimpleNamespace

    from hirocli.runtime import agent_manager as am

    _user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"))
    mgr = am.AgentManager(SimpleNamespace(workspace_path=house, preferences=None),
                          SimpleNamespace(graph_subscriber=None, enqueue_outbound=None))
    asyncio.run(mgr._mark_loaded_skills("m-1", ["about_you", "wind_down"]))
    asyncio.run(mgr._mark_loaded_skills("m-1", []))  # a turn that loaded none leaves the mark as it is
    [row] = asyncio.run(list_messages(house, conversation_id))
    assert row["metadata"][MARK_KEY] == ["about_you", "wind_down"]
    assert row["metadata"]["agent"]["tools"][0]["name"] == "skill_read"  # beside the turn's tool record


# -- the skill in use, named beside the person's new message ------------------------------------------------------------

LEADS = ("- **Michel leads:** when Michel asks something or chooses what to talk about, that is what matters to Michel "
         "now: reply to it.")
CARRIES_ON = ("- **A skill in use carries on:** About you is in use in this conversation: you read it earlier, and its "
              "text is in the conversation. While Michel hasn't taken the conversation elsewhere, keep going with it "
              "the way its text says.")


def test_a_reply_names_the_skill_in_use_under_replying_and_a_reply_with_none_loaded_doesnt(house: Path) -> None:
    """Michel's words (the real-AI test's phase 3): the rule closes "## Replying", after "Michel leads"."""
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1")
    before = _shown(house, user_id, conversation_id, "m-1", name="Michel")["turn_context"]
    assert f"{LEADS}\n\n## Manners" in before and "A skill in use" not in before

    _says(house, conversation_id, "m-2", _read("About you"), marked=("about_you",))
    _says(house, conversation_id, "m-3")
    shown = _shown(house, user_id, conversation_id, "m-3", name="Michel")
    assert shown["skills_loaded"] == ["about_you"]
    replying = shown["turn_context"].split("## Replying\n\n")[1].split("\n\n## Manners")[0]
    clock, rules = replying.split("\n\n")
    assert clock.startswith("Now (the house's time): ") and rules == f"{LEADS}\n{CARRIES_ON}"
    assert shown["turn_context"].count("A skill in use") == 1 and "A skill in use" not in shown["turn_context_after"]


def test_a_conversation_gone_quiet_has_no_skill_in_use(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=600, marked=("about_you",))
    _says(house, conversation_id, "m-2")
    assert "A skill in use" not in _shown(house, user_id, conversation_id, "m-2", name="Michel")["turn_context"]


def test_several_skills_in_use_are_all_named_in_the_order_loaded() -> None:
    assert skill_in_use_rule([], "Dina") == ""
    assert skill_in_use_rule(["About you"], "Michel") == CARRIES_ON
    assert skill_in_use_rule(["About you", "Trip plan"], "Dina") == (
        "- **A skill in use carries on:** About you and Trip plan are in use in this conversation: you read them "
        "earlier, and their texts are in the conversation. While Dina hasn't taken the conversation elsewhere, keep "
        "going with them the way their texts say.")
    assert skill_in_use_rule(["About you", "Trip plan", "Recipes"], "").startswith(
        "- **A skill in use carries on:** About you, Trip plan and Recipes are in use in this conversation: ")
    assert "While the person hasn't taken" in skill_in_use_rule(["About you"], "")


def test_two_skills_loaded_in_a_conversation_are_both_named_in_its_replies(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", minutes_ago=5, marked=("wind_down",))
    _says(house, conversation_id, "m-2", minutes_ago=3, marked=("about_you",))
    _says(house, conversation_id, "m-3")
    shown = _shown(house, user_id, conversation_id, "m-3", name="Michel")["turn_context"]
    assert "Evening wind-down and About you are in use in this conversation: you read them earlier" in shown


def test_the_rule_is_the_last_of_the_replying_section_or_closes_an_owners_text_with_no_such_section() -> None:
    rule = "- **A skill in use carries on:** x"
    assert with_skill_in_use("## Replying\n\nNow.\n\n- one\n\n## Manners\n\n- two", rule) == (
        f"## Replying\n\nNow.\n\n- one\n{rule}\n\n## Manners\n\n- two")
    # a section with no rule of its own, and one that ends the text
    assert with_skill_in_use("## Replying\n\nNow.\n\n## Manners", rule) == f"## Replying\n\nNow.\n\n{rule}\n\n## Manners"
    assert with_skill_in_use("## Objective\n\nBe kind.\n\n## Replying\n\n- one", rule) == (
        f"## Objective\n\nBe kind.\n\n## Replying\n\n- one\n{rule}")
    # no such heading (an owner's own text, or one that still says "## Answering"): the rule closes the text
    assert with_skill_in_use("## Answering\n\n- one\n\n## Manners\n\n- two", rule) == (
        f"## Answering\n\n- one\n\n## Manners\n\n- two\n\n{rule}")
    assert with_skill_in_use("", rule) == rule and with_skill_in_use("Be brief.", "") == "Be brief."


def test_a_reply_on_an_owners_own_instructions_reads_the_skill_in_use_after_the_time(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=5, marked=("about_you",))
    _says(house, conversation_id, "m-2")
    prefs = WorkspacePreferencesRuntime(house)
    prefs.change(lambda p: setattr(p.chat, "instructions", "Be brief with {name}."))
    shown = _shown(house, user_id, conversation_id, "m-2", prefs, name="Michel")["turn_context"]
    start, clock, rule = shown.split("\n\n")[:3]
    assert start == "Be brief with Michel." and clock.startswith("Now (the house's time): ") and rule == CARRIES_ON


# -- the history: a loaded skill's text, once, where it was read ---------------------------------------------------------


def _history(house: Path, conversation_id: int, current: str, limit: int = 6) -> list[Any]:
    return chat_history.history(house, conversation_id, current, limit, quiet=QUIET)


def test_the_history_shows_a_loaded_skills_text_once_inside_hiros_reply(house: Path) -> None:
    _user_id, conversation_id = _michel(house)
    other = {"id": "c2", "name": "reminder_find", "status": "completed", "args": "{}", "result": "No reminder."}
    _says(house, conversation_id, "m-1", _read("About you"), _read("About you"), other, minutes_ago=20,
          marked=("about_you",))
    _replies(house, conversation_id, "m-1", "So, what do you do?", minutes_ago=20)
    _says(house, conversation_id, "m-2", minutes_ago=10)
    _replies(house, conversation_id, "m-2", "Nice.", minutes_ago=10)
    _says(house, conversation_id, "m-3")
    history = _history(house, conversation_id, "m-3")
    assert [type(m) for m in history] == [HumanMessage, AIMessage, HumanMessage, AIMessage]
    assert history[1].content == f"{LOADED_HERE}\n[I used reminder_find: No reminder.]\nSo, what do you do?"
    assert "[I used skill_read" not in "".join(str(m.content) for m in history)  # only skills: no short line
    assert sum(str(m.content).count(ABOUT_YOU_TEXT) for m in history) == 1


def test_the_window_keeps_the_exchange_that_loaded_a_skill_until_the_conversation_ends(house: Path) -> None:
    _user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=40, marked=("about_you",))
    _replies(house, conversation_id, "m-1", "So, what do you do?", minutes_ago=40)
    for at, msg_id in ((30, "m-2"), (20, "m-3")):
        _says(house, conversation_id, msg_id, minutes_ago=at)
        _replies(house, conversation_id, msg_id, f"Reply to {msg_id}", minutes_ago=at)
    _says(house, conversation_id, "m-4")
    # a window of 2 holds the last exchange, and the older one that loaded the skill
    kept = _history(house, conversation_id, "m-4", limit=2)
    assert [str(m.content) for m in kept] == ["hello", f"{LOADED_HERE}\nSo, what do you do?", "hello",
                                              "Reply to m-3"]
    # with the skills off, the window is the window
    plain = chat_history.history(house, conversation_id, "m-4", 2)
    assert [str(m.content) for m in plain] == ["hello", "Reply to m-3"]


def test_once_the_conversation_ends_the_skill_leaves_the_window_and_its_text_goes(house: Path) -> None:
    _user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=600, marked=("about_you",))
    _replies(house, conversation_id, "m-1", "So, what do you do?", minutes_ago=600)
    for at, msg_id in ((30, "m-2"), (20, "m-3")):
        _says(house, conversation_id, msg_id, minutes_ago=at)
        _replies(house, conversation_id, msg_id, f"Reply to {msg_id}", minutes_ago=at)
    _says(house, conversation_id, "m-4")
    assert [str(m.content) for m in _history(house, conversation_id, "m-4", limit=2)] == ["hello", "Reply to m-3"]
    # within the window, the read of a conversation that ended shows nothing: no text, no short line
    wide = _history(house, conversation_id, "m-4", limit=10)
    assert str(wide[1].content) == "So, what do you do?"


def test_a_conversation_hiro_started_with_a_skill_has_its_text_inside_his_message(house: Path) -> None:
    _user_id, conversation_id = _michel(house)
    _started(house, conversation_id, "How old are you, by the way?", "about_you", minutes_ago=600)
    _says(house, conversation_id, "m-1")
    [started] = _history(house, conversation_id, "m-1")
    content = str(started.content)
    assert content.startswith(f"{LOADED_HERE}\n[I started this, ")
    assert content.endswith("How old are you, by the way?")


# -- a whole conversation ----------------------------------------------------------------------------------------------


@dataclass
class _Ctx:
    workspace_path: Path
    device_names: Any = None


async def _turn(house: Path, user_id: int, conversation_id: int, msg_id: str, responses: list[Any]) -> dict[str, Any]:
    """One whole turn of the chat graph with a scripted model, as a real turn runs: its tool calls kept on its
    message (the graph events' subscriber), its end marking the skills it loaded, its reply kept. Answers the turn's
    final state."""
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
    with rights.acting_as(owner), loaded.turn_loads() as turn:
        result = await run_graph(compiled, state)

    async def emit(_msg: UnifiedMessage) -> None: ...

    kept = GraphEventSubscriber(ctx=_Ctx(house), emit_outbound=emit)  # type: ignore[arg-type]
    kept.begin_run(inbound, pk)
    for event in result.events:
        if event.get("event") == GRAPH_TOOL_COMPLETED:
            await kept.dispatch(inbound, GRAPH_TOOL_COMPLETED, event.get("payload") or event)
    await asyncio.to_thread(loaded.mark, house, msg_id, turn.read)  # the agent manager's end of a turn
    await asyncio.to_thread(_replies, house, conversation_id, msg_id, str(result.final.get("reply_text") or ""))
    return result.final


def _answers(final: dict[str, Any]) -> list[str]:
    return [str(m.content) for m in final["messages"] if getattr(m, "name", "") == "skill_read"]


@pytest.mark.asyncio
async def test_in_a_conversation_hiro_reads_a_skill_once_and_has_it_for_the_rest(house: Path) -> None:
    """The phase's flow, end to end: Hiro picks a skill from the list and reads it; a second read in that turn and in
    the next answers it is already loaded; the next turn's history has its text, once, where it was read."""
    user_id, conversation_id = _michel(house)

    first = await _turn(house, user_id, conversation_id, "m-1",
                        [ai_tool_call("skill_read", {"skill": "About you"}),
                         ai_tool_call("skill_read", {"skill": "about you"}), ai_text("So, what do you do?")])
    assert "| About you | you want to know the person better |" in first["turn_context_after"]
    assert first["skills_loaded"] == [] and first["reply_text"] == "So, what do you do?"
    assert _answers(first) == [FIRST_READ, ALREADY_LOADED]
    [mine] = [r for r in await list_messages(house, conversation_id) if r["external_id"] == "m-1"]
    assert mine["metadata"][MARK_KEY] == ["about_you"]

    second = await _turn(house, user_id, conversation_id, "m-2",
                         [ai_tool_call("skill_read", {"skill": "About you"}), ai_text("Fair enough.")])
    assert second["skills_loaded"] == ["about_you"] and _answers(second) == [ALREADY_LOADED]
    shown = [str(m.content) for m in second["messages"]]
    assert f"{LOADED_HERE}\nSo, what do you do?" in shown
    assert sum(text.count(ABOUT_YOU_TEXT) for text in shown) == 1
    [later] = [r for r in await list_messages(house, conversation_id) if r["external_id"] == "m-2"]
    assert MARK_KEY not in later["metadata"]  # an already loaded skill marks nothing new


# -- the tool ----------------------------------------------------------------------------------------------------------


def _nodes(house: Path) -> LLMNodes:
    registry_ = ToolRegistry()
    registry_.register_all(all_tools())
    config = ChatGraphConfig(model=ScriptedChatModel(responses=[]), tools=[to_langchain(t) for t in registry_.hiro_tools()],
                             model_id="fake:model", system_prompt="You are Hiro.")
    return LLMNodes(make_agent_services(house), config)


def _hiro_calls(house: Path, *calls: dict[str, Any], turn: loaded.TurnLoads | None = None) -> list[Any]:
    """Hiro calls skill_read in one round of a turn of the owner's; the tool's answers, as the model reads them."""
    state = {"messages": [AIMessage(content="", tool_calls=[{"name": "skill_read", "args": args, "id": f"c{n}"}
                                                            for n, args in enumerate(calls)])],
             "tools_offered": ["skill_read"], "inbound_id": "m-1", "chat_channel_id": 1}
    owner = Acting(person_id="p-owner", name="Michel", user_id=1, owner=True, workspace_path=house)
    with rights.acting_as(owner), loaded.turn_loads(turn):
        out = asyncio.run(_nodes(house).tools_node(state, lambda _e: None))
    return [m.content for m in out["messages"]]


def test_a_first_read_answers_the_skills_whole_text_in_plain_words(house: Path, caplog) -> None:
    caplog.set_level(logging.INFO, logger="SKILLS")
    turn = loaded.TurnLoads()
    assert _hiro_calls(house, {"skill": "about you"}, turn=turn) == [FIRST_READ]
    assert turn.read == ["about_you"]
    assert any("Hiro read About you" in r.getMessage() and r.levelno == logging.INFO for r in caplog.records)


def test_a_second_read_in_the_same_turn_answers_already_loaded(house: Path) -> None:
    turn = loaded.TurnLoads()
    assert _hiro_calls(house, {"skill": "About you"}, {"skill": "about_you"}, turn=turn) == [FIRST_READ, ALREADY_LOADED]
    # and in the turn's next round
    assert _hiro_calls(house, {"skill": "About you"}, turn=turn) == [ALREADY_LOADED]
    assert turn.read == ["about_you"]


def test_a_skill_the_conversation_loaded_before_answers_already_loaded(house: Path) -> None:
    turn = loaded.TurnLoads(before={"about_you"})
    assert _hiro_calls(house, {"skill": "About you"}, {"skill": "Evening wind-down"}, turn=turn)[0] == ALREADY_LOADED
    assert turn.read == ["wind_down"]  # only a first read is the turn's to mark


def test_a_name_that_is_no_skill_is_answered_with_the_skills_there_are(house: Path, caplog) -> None:
    caplog.set_level(logging.INFO)
    assert _hiro_calls(house, {"skill": "the news"}) == [
        'There is no skill named "the news". Your skills: About you, Evening wind-down.']
    # An expected miss, no problem line from the skills. Fix: the test read every area's lines, and failed when the
    # bus warned of a dropped event (the preferences' first save, after another test's loop had gone) in its worker.
    assert not [r for r in caplog.records if r.name == "SKILLS" and r.levelno >= logging.WARNING]


def test_the_skills_name_is_required(house: Path) -> None:
    tool = SkillReadTool()
    assert tool.params["skill"].required
    assert to_langchain(tool).args_schema.model_json_schema()["required"] == ["skill"]  # no call without a skill
    assert tool.description == (
        "Read one of your skills in full: its text says how to act on it. Name it in `skill`, as your list of skills "
        "gives it. A skill you read stays with you for the rest of the conversation.")
    assert tool.params["skill"].description == "The skill's name, as your list of skills gives it"
    assert tool.shown_help == "Hiro reads one of its skills in full when it picks it."
    # A call the model sends with an empty name anyway names no skill
    assert _hiro_calls(house, {"skill": ""})[0].startswith('There is no skill named "".')


def test_the_tool_only_reads(house: Path) -> None:
    """It keeps nothing: no file, no row. The turn's end marks what it loaded."""
    from hirocli.domain.data_store import ensure_data_db
    from hirocli.domain.db import ensure_db

    ensure_db(house)
    ensure_data_db(house)
    WorkspacePreferencesRuntime(house)  # a new workspace's settings file is written at its first read

    def files() -> dict[str, tuple[int, int]]:
        return {str(p.relative_to(house)): (p.stat().st_size, p.stat().st_mtime_ns)
                for p in house.rglob("*") if p.is_file() and "logs" not in p.parts}

    before = files()
    assert SkillReadTool().execute(skill="About you", workspace_path=house) == FIRST_READ  # outside a turn
    assert files() == before


def test_with_memory_off_the_tool_has_no_skill_to_read(house: Path) -> None:
    WorkspacePreferencesRuntime(house).change(lambda p: setattr(p.memory, "enabled", False))
    assert SkillReadTool().execute(skill="About you", workspace_path=house) == 'There is no skill named "About you".'


def test_the_initiation_turn_is_handed_the_replys_own_skill_tool(house: Path) -> None:
    from types import SimpleNamespace

    from hirocli.runtime import agent_manager as am
    from hirocli.tools.langchain_adapter import HIRO_TOOL

    registry_ = ToolRegistry()
    registry_.register_all(all_tools())
    mgr = am.AgentManager(SimpleNamespace(workspace_path=house, preferences=None),
                          SimpleNamespace(graph_subscriber=None, enqueue_outbound=None))
    mgr._tool_registry = registry_
    (tool,) = mgr._wake_tools()
    assert tool.name == "skill_read" and type(tool.metadata[HIRO_TOOL]) is SkillReadTool
    mgr._tool_registry = None
    assert mgr._wake_tools() == []


# -- Hiro's tools are the same in every turn --------------------------------------------------------------------------


def test_hiros_tools_are_the_same_in_every_turn(house: Path) -> None:
    registry_ = ToolRegistry()
    registry_.register_all(all_tools())
    owner = Acting(person_id="p-owner", name="Michel", user_id=1, owner=True, workspace_path=house)
    on, off = tools_offered(registry_, owner, tools_enabled=True), tools_offered(registry_, owner, tools_enabled=False)
    # Only the owner's agent tools change them (the web is there with them on), never the turn or its conversation
    assert on == sorted([*off, "web_open", "web_search"]) and "skill_read" in off and off == sorted(off)
    # the model is bound to the same tools, in the same order, whatever the conversation has loaded
    nodes = _nodes(house)
    assert nodes.bound_for(on) is nodes.bound_for(list(reversed(on)))
    assert SkillReadTool().in_instructions == "" and asyncio.run(SkillReadTool().turn_description()) is None
    assert [type(t) for t in all_tools() if t.name == "skill_read"] == [SkillReadTool]
