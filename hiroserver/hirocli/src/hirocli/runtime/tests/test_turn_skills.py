"""What a turn is shown of the skills, and the two tools that take one up and leave it (Hiro Row 1 - Mind B; the
harness plan, phase 1).

- Every turn shows the skills list: one row per skill, with its status for the turn's person and character and its
  last use with them.
- Hiro reads a skill's text with ``skill_read``; it answers in plain text. The skill is then in use until Hiro leaves
  it with ``skill_leave`` or its conversation goes quiet: a second read, in the same turn or a later one, answers that
  it is already loaded.
- A reply that reached its person writes the skills it read and left into the skills' record; one that never did
  changes nothing.
- The history shows the text of a skill in use once, inside Hiro's message where it was read, and keeps that exchange
  however old until the use ends. Other tools keep their short line, and so does a leave.
- A use shows in its own chat only; the skills list says elsewhere when it was last used.
- A skill switched off is in none of it: no row, no text, no line of its reads and leaves, no tool finds it.
- Hiro's tools are the same in every turn, and a wake is offered ``skill_read`` in its own words, and no leaving.
- With long-term memory off, a turn shows the skills and the tool reads them: their switch is their own.
- A reply whose conversation has a skill in use reads, under "## Replying", the rule that names it; a reply with none
  doesn't.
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

from hirocli.domain import skill_records, skill_uses
from hirocli.domain.conversation_channel import person_conversation
from hirocli.domain.data_store import chat_user_id, data_db_path
from hirocli.domain.message_store import _sync_save, patch_message_metadata, persist_inbound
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
from hirocli.services.skills import loaded, registry, uses
from hirocli.tools import all_tools, rights
from hirocli.tools.langchain_adapter import to_langchain
from hirocli.tools.registry import ToolRegistry
from hirocli.tools.rights import Acting
from hirocli.tools.skills import SkillLeaveTool, SkillReadTool, WakeSkillReadTool
from hiro_memory.testing import ScriptedChatModel, ai_text, ai_tool_call

ABOUT_YOU = (
    "name: About you\nwhen: you want to know the person better\n\n"
    "Ask the one thing a friend would be curious about next."
)
WIND_DOWN = "name: Evening wind-down\nwhen: it is late and the person is still up\n\nKeep it short and calm."
ABOUT_YOU_TEXT = "Ask the one thing a friend would be curious about next."
# The approved answers and lines (the design doc's "Draft prompts", approved December 12)
FIRST_READ = f"Skill: About you. It stays with you until you leave it.\n\n{ABOUT_YOU_TEXT}"
ABOUT_YOU_LEFT = ("About you is left. Its text leaves the conversation from your next message, and where it stopped "
                  "is kept in its status.")
ALREADY_LOADED = ("About you is already loaded in this conversation: its text is earlier in the conversation, where it "
                  "was read.")
LOADED_HERE = (f'[I read my skill "About you" here. It stays with me until I leave it. Its text:]\n'
               f"{ABOUT_YOU_TEXT}\n[The skill's text ends here.]")
QUIET = timedelta(minutes=120)


NOTHING = "You know nothing about them for this skill yet."


@pytest.fixture
def house(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A workspace with two skills of its own and no built-in one."""
    monkeypatch.setattr(registry, "BUILT_IN_DIR", tmp_path / "no-built-in")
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


def _another_chat(house: Path, user_id: int) -> int:
    """A second chat of the same person with Hiro."""
    with opened(data_db_path(house)) as conn:
        chat = conn.execute("INSERT INTO channels (name, type, character_id, user_id, created_at) "
                            "VALUES ('Second', 'direct', 'hiro', ?, '')", (user_id,)).lastrowid
        conn.commit()
    return int(chat)


def _ago(minutes: float) -> str:
    return utc_iso(utc_now() - timedelta(minutes=minutes))


def _says(house: Path, conversation_id: int, msg_id: str, *calls: dict[str, Any], minutes_ago: float = 0,
          marked: tuple[str, ...] = ()) -> None:
    """A message of the person's in the chat, with the tool calls its turn kept on it, and the skills its reply read
    kept in the skills' record."""
    pk = asyncio.run(persist_inbound(house, _message(conversation_id, msg_id)))
    meta: dict[str, Any] = {"agent": {"status": "completed", "tools": list(calls)}}
    asyncio.run(patch_message_metadata(house, pk, meta))
    if minutes_ago:
        with opened(data_db_path(house)) as conn:
            conn.execute("UPDATE messages SET created_at = ? WHERE id = ?", (_ago(minutes_ago), pk))
            conn.commit()
    if marked:
        assert skill_uses.write_reply(house, character_id="hiro", message_id=msg_id, read=marked, left={})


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
    uses.keep_start(house, f"start-{minutes_ago}", QUIET)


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
        "`skill_read` before you use it: it stays with you until you leave it with `skill_leave`. A skill you left "
        "says in its status where it stopped.\n\n"
        "| Skill | When it applies | Status | Last used |\n|---|---|---|---|\n"
        f"| About you | you want to know the person better | {NOTHING} | not yet |\n"
        f"| Evening wind-down | it is late and the person is still up | {NOTHING} | not yet |"
    ) in first
    assert "## Skill in use" not in first

    skill_records.start(house, user_id, "hiro", "about_you", "his age")
    skill_records.start(house, user_id, "mira", "about_you", "his work")  # another character's record: not Hiro's
    again = _shown(house, user_id, conversation_id, "m-1")["turn_context_after"]
    assert f"| About you | you want to know the person better | {NOTHING} Asked, no answer yet: his age (" in again
    assert "his work" not in again


def test_a_skills_last_use_is_its_latest_in_a_reply_or_in_a_conversation_hiro_started(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    day = (utc_now() - timedelta(days=3)).astimezone()
    _started(house, conversation_id, "Late again?", "wind_down", minutes_ago=4 * 1440)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=3 * 1440, marked=("about_you",))
    _says(house, conversation_id, "m-2")
    _history(house, conversation_id, "m-2")  # a turn reads its history first, which ends the uses gone quiet
    shown = _shown(house, user_id, conversation_id, "m-2")["turn_context_after"]
    on = f"{day.strftime('%b')} {day.day}"
    assert (f"| About you | you want to know the person better | {NOTHING} The conversation went quiet {on}. | {on}, "
            "in a reply |") in shown
    assert "in a conversation you started |" in shown


def test_with_no_skill_a_turn_shows_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "BUILT_IN_DIR", tmp_path / "no-built-in")
    user_id, conversation_id = _michel(tmp_path)
    shown = _shown(tmp_path, user_id, conversation_id, "m-1")
    assert "Skills" not in shown["turn_context_after"] and shown["skills_loaded"] == []


def test_with_long_term_memory_off_a_turn_shows_the_skills_and_those_in_use(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=5, marked=("about_you",))
    _says(house, conversation_id, "m-2")
    prefs = WorkspacePreferencesRuntime(house)
    prefs.change(lambda p: setattr(p.memory, "enabled", False))
    shown = _shown(house, user_id, conversation_id, "m-2", prefs)
    assert "About you" in shown["turn_context_after"] and shown["skills_loaded"] == ["about_you"]


# -- the skills in use in a conversation --------------------------------------------------------------------------------


def test_a_skill_a_reply_read_is_in_use_until_its_conversation_goes_quiet(house: Path) -> None:
    # the quiet gap is memory's own setting: with a longer one the conversation still goes on, and the use with it
    user_id, conversation_id = _michel(house)
    prefs = WorkspacePreferencesRuntime(house)
    prefs.change(lambda p: setattr(p.memory.extraction, "session_gap_minutes", 720))
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=600, marked=("about_you",))
    _says(house, conversation_id, "m-2")
    shown = _shown(house, user_id, conversation_id, "m-2", prefs)
    assert shown["skills_loaded"] == ["about_you"] and "## Skill in use" not in shown["turn_context_after"]


def test_a_use_whose_conversation_went_quiet_is_ended_at_its_last_message_once_the_history_is_read(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=600, marked=("about_you",))
    _replies(house, conversation_id, "m-1", "So, what do you do?", minutes_ago=600)
    _says(house, conversation_id, "m-2")
    assert _shown(house, user_id, conversation_id, "m-2")["skills_loaded"] == []  # over, ended or not yet
    _history(house, conversation_id, "m-2")
    [use] = skill_uses.of_person(house, user_id, "hiro")
    assert (use.open, use.how, use.ended_in) == (False, skill_uses.QUIET, "r-m-1")
    assert not skill_uses.open_in(house, conversation_id)

    # read again later, it is a use of its own
    assert skill_uses.write_reply(house, character_id="hiro", message_id="m-2", read=["about_you"], left={})
    assert [u.read_at for u in skill_uses.open_in(house, conversation_id)] == ["m-2"]


def test_a_skill_in_use_in_one_chat_shows_in_another_only_as_last_used(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=5, marked=("about_you",))
    other = _another_chat(house, user_id)
    _says(house, other, "o-1")
    shown = _shown(house, user_id, other, "o-1", name="Michel")
    assert shown["skills_loaded"] == [] and "A skill in use" not in shown["turn_context"]
    [row] = [line for line in shown["turn_context_after"].splitlines() if line.startswith("| About you |")]
    assert row.endswith(", in a reply |") and "went quiet" not in row and "Left" not in row
    assert ABOUT_YOU_TEXT not in "".join(str(m.content) for m in _history(house, other, "o-1"))
    assert _shown(house, user_id, conversation_id, "")["skills_loaded"] == ["about_you"]  # and goes on in its own


def test_a_skill_switched_off_is_out_of_sight_until_it_is_on_again(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    leave = {**_read("Evening wind-down"), "name": "skill_leave", "result": "Evening wind-down is left."}
    _says(house, conversation_id, "m-1", _read("About you"), leave, minutes_ago=5, marked=("about_you",))
    _replies(house, conversation_id, "m-1", "So, what do you do?", minutes_ago=5)
    _says(house, conversation_id, "m-2")
    skill_records.start(house, user_id, "hiro", "about_you", "his age")

    def switched(*off: str) -> tuple[str, str]:
        prefs = WorkspacePreferencesRuntime(house)
        prefs.change(lambda p: setattr(p.chat, "skills_off", list(off)))
        shown = _shown(house, user_id, conversation_id, "m-2", prefs, name="Michel")
        return (shown["turn_context"] + shown["turn_context_after"],
                "\n".join(str(m.content) for m in _history(house, conversation_id, "m-2")))

    context, history = switched("about_you", "wind_down")
    assert "About you" not in context + history and "wind-down" not in context + history
    assert "his age" not in context and "## Skills" not in context and ABOUT_YOU_TEXT not in history
    assert history == "hello\nSo, what do you do?"
    assert _hiro_calls(house, {"skill": "About you"}) == ['There is no skill named "About you".']

    # On again, it is there to take up, with what it had; the use the switch stopped isn't in use again
    context, history = switched("wind_down")
    assert "| About you |" in context and "his age" in context and ABOUT_YOU_TEXT not in history
    assert "wind-down" not in context + history
    assert [(u.how, u.ended_in) for u in skill_uses.of_person(house, user_id, "hiro")] == [("off", "r-m-1")]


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
    assert shown["skills_loaded"] == []
    assert f"| About you | you want to know the person better | {NOTHING} | not yet |" in shown["turn_context_after"]


def _manager(house: Path) -> Any:
    from types import SimpleNamespace

    from hirocli.runtime import agent_manager as am

    return am.AgentManager(SimpleNamespace(workspace_path=house, preferences=None),
                           SimpleNamespace(graph_subscriber=None, enqueue_outbound=None))


def test_a_replys_end_keeps_the_skills_it_read_and_left(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1")
    turn = loaded.TurnLoads()
    turn.add("about_you")
    turn.add("wind_down")
    turn.leave("wind_down", LEFT_IT)
    asyncio.run(_manager(house)._keep_skills("m-1", "hiro", turn))
    asyncio.run(_manager(house)._keep_skills("m-1", "hiro", loaded.TurnLoads()))  # a reply that did nothing
    assert [(u.skill, u.read_at, u.open) for u in skill_uses.of_person(house, user_id, "hiro")] == [
        ("about_you", "m-1", True), ("wind_down", "m-1", False)]


def test_a_replys_skills_that_cant_be_kept_are_an_error_line_and_the_turn_goes_on(
        house: Path, monkeypatch: pytest.MonkeyPatch, caplog) -> None:
    def fails(*_args: Any, **_kwargs: Any) -> bool:
        raise RuntimeError("the disk is full")

    monkeypatch.setattr(skill_uses, "write_reply", fails)
    caplog.set_level(logging.INFO, logger="AGENT")
    turn = loaded.TurnLoads()
    turn.add("about_you")
    asyncio.run(_manager(house)._keep_skills("m-1", "hiro", turn))  # never raises
    [line] = [r for r in caplog.records if r.levelno >= logging.WARNING and "skills a reply read" in r.getMessage()]
    assert line.levelno == logging.ERROR and line.exc_info is not None


# -- the skill in use, named beside the person's new message ------------------------------------------------------------

LEADS = ("- **Michel leads:** when Michel asks something or chooses what to talk about, that is what matters to Michel "
         "now: reply to it.")
# The rule after it, whose words test_prompts.py pins
EMOJI_RULE = "- **An emoji on Michel's message:** "
CARRIES_ON = ("- **A skill in use carries on:** About you is in use in this conversation: you read it earlier, and its "
              "text is in the conversation. Keep going with it the way its text says. A skill's stretch ends when you "
              "stop following it: Michel has lost interest in it, it was interrupted before it was finished, it has "
              "nothing left to do, or its text says it is done. In the turn it ends, leave it with `skill_leave` before "
              "you reply: the conversation then goes on without it, and you can come back to it later where it stopped.")
LEFT_IT = skill_uses.Leave("lost_interest", "Asked about his work, his weekends are left")


def test_a_reply_names_the_skill_in_use_under_replying_and_a_reply_with_none_loaded_doesnt(house: Path) -> None:
    """Michel's words (the real-AI test's phase 3): the rule closes "## Replying"."""
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1")
    before = _shown(house, user_id, conversation_id, "m-1", name="Michel")["turn_context"]
    assert f"{LEADS}\n{EMOJI_RULE}" in before and "A skill in use" not in before

    _says(house, conversation_id, "m-2", _read("About you"), marked=("about_you",))
    _says(house, conversation_id, "m-3")
    shown = _shown(house, user_id, conversation_id, "m-3", name="Michel")
    assert shown["skills_loaded"] == ["about_you"]
    replying = shown["turn_context"].split("## Replying\n\n")[1].split("\n\n## Manners")[0]
    clock, rules = replying.split("\n\n")
    assert clock.startswith("Now (the house's time): ") and rules.startswith(f"{LEADS}\n{EMOJI_RULE}")
    assert rules.endswith(f"\n{CARRIES_ON}") and rules.count("\n") == 2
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
        "earlier, and their texts are in the conversation. Keep going with them the way their texts say. A skill's "
        "stretch ends when you stop following it: Dina has lost interest in it, it was interrupted before it was finished, it "
        "has nothing left to do, or its text says it is done. In the turn it ends, leave it with `skill_leave` before you "
        "reply: the conversation then "
        "goes on without it, and you can come back to it later where it stopped.")
    assert skill_in_use_rule(["About you", "Trip plan", "Recipes"], "").startswith(
        "- **A skill in use carries on:** About you, Trip plan and Recipes are in use in this conversation: ")
    assert "stop following it: the person has lost interest" in skill_in_use_rule(["About you"], "")


def test_two_skills_in_use_are_both_named_and_one_left_leaves_the_other(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", minutes_ago=5, marked=("wind_down",))
    _says(house, conversation_id, "m-2", minutes_ago=3, marked=("about_you",))
    _says(house, conversation_id, "m-3")
    shown = _shown(house, user_id, conversation_id, "m-3", name="Michel")["turn_context"]
    assert "Evening wind-down and About you are in use in this conversation: you read them earlier" in shown

    # Hiro leaves one in that reply: the next has the other alone, and the list says where the one left stopped
    _replies(house, conversation_id, "m-3", "Off to bed, then.")
    skill_uses.write_reply(house, character_id="hiro", message_id="m-3", read=[], left={"wind_down": LEFT_IT})
    _says(house, conversation_id, "m-4")
    after = _shown(house, user_id, conversation_id, "m-4", name="Michel")
    assert after["skills_loaded"] == ["about_you"] and CARRIES_ON in after["turn_context"]
    [row] = [line for line in after["turn_context_after"].splitlines() if line.startswith("| Evening wind-down |")]
    assert ": they lost interest. Where it stopped: Asked about his work, his weekends are left |" in row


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
    prefs.change(lambda p: (setattr(p.chat, "instructions", "Be brief with {name}."),
                            setattr(p.chat, "manners", "Be polite.")))
    shown = _shown(house, user_id, conversation_id, "m-2", prefs, name="Michel")["turn_context"]
    start, manners, clock, rule = shown.split("\n\n")[:4]
    assert (start, manners) == ("Be brief with Michel.", "Be polite.") and clock.startswith("Now (the house's time): ") and rule == CARRIES_ON


# -- the history: a loaded skill's text, once, where it was read ---------------------------------------------------------


def _history(house: Path, conversation_id: int, current: str, limit: int = 6) -> list[Any]:
    return chat_history.history(house, conversation_id, current, limit, character_id="hiro", quiet=QUIET)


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


def test_a_skill_left_takes_its_text_out_of_the_next_messages_history_and_its_leave_keeps_its_line(house: Path) -> None:
    _user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=20, marked=("about_you",))
    _replies(house, conversation_id, "m-1", "So, what do you do?", minutes_ago=20)
    left = {"id": "c9", "name": "skill_leave", "status": "completed", "result": "About you is left.",
            "args": tool_args_one_line({"skill": "About you", "why": "lost_interest", "where": "his work"})}
    _says(house, conversation_id, "m-2", left, minutes_ago=10)
    _replies(house, conversation_id, "m-2", "Fair enough.", minutes_ago=10)
    skill_uses.write_reply(house, character_id="hiro", message_id="m-2", read=[], left={"about_you": LEFT_IT})
    _says(house, conversation_id, "m-3")
    assert [str(m.content) for m in _history(house, conversation_id, "m-3")] == [
        "hello", "So, what do you do?", "hello", "[I used skill_leave: About you is left.]\nFair enough."]


def test_a_use_older_than_the_rows_a_turn_reads_reads_back_to_its_own_message(
        house: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chat_history, "_ROWS_READ", 6)
    _user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-0", _read("About you"), minutes_ago=100, marked=("about_you",))
    _replies(house, conversation_id, "m-0", "So, what do you do?", minutes_ago=100)
    for n in range(1, 10):
        _says(house, conversation_id, f"m-{n}", minutes_ago=100 - 9 * n)
        _replies(house, conversation_id, f"m-{n}", f"Reply {n}", minutes_ago=100 - 9 * n)
    _says(house, conversation_id, "m-now")
    shown = _history(house, conversation_id, "m-now", limit=4)
    assert str(shown[1].content) == f"{LOADED_HERE}\nSo, what do you do?" and len(shown) == 20


def test_the_window_keeps_every_exchange_since_a_skill_in_use_was_read(house: Path) -> None:
    _user_id, conversation_id = _michel(house)
    _says(house, conversation_id, "m-1", _read("About you"), minutes_ago=40, marked=("about_you",))
    _replies(house, conversation_id, "m-1", "So, what do you do?", minutes_ago=40)
    for at, msg_id in ((30, "m-2"), (20, "m-3")):
        _says(house, conversation_id, msg_id, minutes_ago=at)
        _replies(house, conversation_id, msg_id, f"Reply to {msg_id}", minutes_ago=at)
    _says(house, conversation_id, "m-4")
    # a window of 2 would hold the last exchange alone
    kept = _history(house, conversation_id, "m-4", limit=2)
    assert [str(m.content) for m in kept] == ["hello", f"{LOADED_HERE}\nSo, what do you do?", "hello",
                                              "Reply to m-2", "hello", "Reply to m-3"]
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
    message (the graph events' subscriber), its reply kept, then what it did with the skills. Answers the turn's final
    state."""
    inbound = _message(conversation_id, msg_id)
    pk = await persist_inbound(house, inbound)
    prefs = WorkspacePreferencesRuntime(house)
    services = make_agent_services(house, preferences=prefs, memory=FakeMemory())
    compiled = ChatAgentGraph(services).build(ChatGraphConfig(
        model=ScriptedChatModel(responses=responses), model_id="fake:model",
        tools=[to_langchain(SkillReadTool()), to_langchain(SkillLeaveTool())], system_prompt="You are Hiro."))
    state = {"inbound_id": msg_id, "chat_channel_id": conversation_id, "thread_id": f"t-{msg_id}",
             "character_id": "hiro", "data_user_id": user_id, "model_id": "fake:model", "request_voice_reply": False,
             "voice_input_allowed": True, "tools_enabled": False, "tools_offered": ["skill_read", "skill_leave"],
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
    await asyncio.to_thread(_replies, house, conversation_id, msg_id, str(result.final.get("reply_text") or ""))
    await _manager(house)._keep_skills(msg_id, "hiro", turn)
    return result.final


def _answers(final: dict[str, Any], tool: str = "skill_read") -> list[str]:
    return [str(m.content) for m in final["messages"] if getattr(m, "name", "") == tool]


@pytest.mark.asyncio
async def test_hiro_takes_a_skill_up_follows_it_leaves_it_and_takes_it_up_again(house: Path) -> None:
    """The phase's flow, end to end: Hiro picks a skill from the list and reads it; a second read in that turn and in
    the next answers it is already loaded; the next turn's history has its text, once, where it was read. Hiro leaves
    it: the turn after has none of its text, only where it stopped; read again, it is a second use."""
    user_id, conversation_id = _michel(house)

    first = await _turn(house, user_id, conversation_id, "m-1",
                        [ai_tool_call("skill_read", {"skill": "About you"}),
                         ai_tool_call("skill_read", {"skill": "about you"}), ai_text("So, what do you do?")])
    assert "| About you | you want to know the person better |" in first["turn_context_after"]
    assert first["skills_loaded"] == [] and first["reply_text"] == "So, what do you do?"
    assert _answers(first) == [FIRST_READ, ALREADY_LOADED]
    assert [u.read_at for u in skill_uses.open_in(house, conversation_id)] == ["m-1"]

    second = await _turn(house, user_id, conversation_id, "m-2",
                         [ai_tool_call("skill_read", {"skill": "About you"}), ai_text("Fair enough.")])
    assert second["skills_loaded"] == ["about_you"] and _answers(second) == [ALREADY_LOADED]
    shown = [str(m.content) for m in second["messages"]]
    assert f"{LOADED_HERE}\nSo, what do you do?" in shown
    assert sum(text.count(ABOUT_YOU_TEXT) for text in shown) == 1
    assert len(skill_uses.of_person(house, user_id, "hiro")) == 1  # one in use already opens no second

    leave = {"skill": "About you", "why": "lost_interest", "where": "Asked about his work, his weekends are left"}
    third = await _turn(house, user_id, conversation_id, "m-3",
                        [ai_tool_call("skill_leave", leave), ai_text("Sure, let's talk football.")])
    assert _answers(third, "skill_leave") == [ABOUT_YOU_LEFT]
    assert third["skills_loaded"] == ["about_you"]  # nothing sent to the model changes inside the reply

    fourth = await _turn(house, user_id, conversation_id, "m-4",
                         [ai_tool_call("skill_read", {"skill": "About you"}), ai_text("And your weekends?")])
    assert fourth["skills_loaded"] == [] and _answers(fourth) == [FIRST_READ]
    before = [str(m.content) for m in fourth["messages"] if getattr(m, "name", "") != "skill_read"]
    assert not any(ABOUT_YOU_TEXT in text for text in before)
    assert "they lost interest. Where it stopped: Asked about his work, his weekends are left" in (
        fourth["turn_context_after"])
    kept = skill_uses.of_person(house, user_id, "hiro")
    assert [(u.read_at, u.how, u.why, u.stands, u.ended_in) for u in kept] == [
        ("m-1", "left", "lost_interest", leave["where"], "m-3"), ("m-4", "", "", "", "")]


# -- the tool ----------------------------------------------------------------------------------------------------------


def _nodes(house: Path) -> LLMNodes:
    registry_ = ToolRegistry()
    registry_.register_all(all_tools())
    config = ChatGraphConfig(model=ScriptedChatModel(responses=[]), tools=[to_langchain(t) for t in registry_.hiro_tools()],
                             model_id="fake:model", system_prompt="You are Hiro.")
    return LLMNodes(make_agent_services(house), config)


def _hiro_calls(house: Path, *calls: dict[str, Any], turn: loaded.TurnLoads | None = None,
                tool: str = "skill_read") -> list[Any]:
    """Hiro calls a skills' tool in one round of a turn of the owner's; its answers, as the model reads them."""
    state = {"messages": [AIMessage(content="", tool_calls=[{"name": tool, "args": args, "id": f"c{n}"}
                                                            for n, args in enumerate(calls)])],
             "tools_offered": ["skill_read", "skill_leave"], "inbound_id": "m-1", "chat_channel_id": 1}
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
        "gives it. A skill you read stays with you until you leave it with `skill_leave`.")
    assert tool.params["skill"].description == "The skill's name, as your list of skills gives it"
    assert tool.shown_help == "Hiro reads one of its skills in full when it picks it."
    # A call the model sends with an empty name anyway names no skill
    assert _hiro_calls(house, {"skill": ""})[0].startswith('There is no skill named "".')


def test_a_leave_takes_a_skill_in_use_out_of_the_turns_set_with_why_and_where_it_stopped(house: Path) -> None:
    turn = loaded.TurnLoads(before={"about_you"})
    call = {"skill": "about you", "why": "nothing_left", "where": "Everything I wanted to know, I know."}
    assert _hiro_calls(house, call, call, turn=turn, tool="skill_leave") == [
        ABOUT_YOU_LEFT, "About you isn't in use in this conversation."]
    assert turn.left == {"about_you": skill_uses.Leave("nothing_left", "Everything I wanted to know, I know.")}
    # Read again in the same turn, it stays in use as if never left
    assert _hiro_calls(house, {"skill": "About you"}, turn=turn) == [FIRST_READ]
    assert turn.left == {} and turn.read == [] and turn.has("about_you")


def test_a_skill_interrupted_before_it_was_finished_is_left_as_such(house: Path) -> None:
    """Spilled wine in the middle of a talk about them was kept as "they lost interest", and Hiro never came back."""
    turn = loaded.TurnLoads(before={"about_you"})
    call = {"skill": "About you", "why": "interrupted", "where": "Asked about his work; his weekends are left"}
    assert _hiro_calls(house, call, turn=turn, tool="skill_leave") == [ABOUT_YOU_LEFT]
    assert turn.left == {"about_you": skill_uses.Leave("interrupted", "Asked about his work; his weekends are left")}


def test_a_leave_of_a_skill_not_in_use_or_of_none_there_is_changes_nothing(house: Path) -> None:
    turn = loaded.TurnLoads()
    said = {"why": "lost_interest", "where": "x"}
    assert _hiro_calls(house, {"skill": "About you", **said}, {"skill": "the news", **said}, turn=turn,
                       tool="skill_leave") == ["About you isn't in use in this conversation.",
                                               'There is no skill named "the news".']
    assert turn.left == {}


def test_a_leave_names_its_skill_one_of_four_reasons_and_where_it_stopped(house: Path) -> None:
    schema = to_langchain(SkillLeaveTool()).args_schema.model_json_schema()
    assert sorted(schema["required"]) == ["skill", "where", "why"]
    assert schema["properties"]["why"]["enum"] == list(skill_uses.WHY_WORDS) == [
        "lost_interest", "interrupted", "nothing_left", "its_text_says_done"]
    assert schema["properties"]["why"]["description"] == "lost_interest, interrupted, nothing_left or its_text_says_done"
    assert SkillLeaveTool().description == (
        "Leave a skill in use, in the turn you stop following it: the person has lost interest in it, it was "
        "interrupted before it was finished, it has nothing left to do, or its text says it is done. Call it before you "
        "write your reply. The skill's text then leaves "
        "the conversation, and what you write in `where` is kept in its status, for coming back to it.")
    # A reason that is none of them doesn't run
    turn = loaded.TurnLoads(before={"about_you"})
    _hiro_calls(house, {"skill": "About you", "why": "bored", "where": "x"}, turn=turn, tool="skill_leave")
    assert turn.left == {}


def test_the_tools_write_nothing(house: Path) -> None:
    """They keep nothing: no file, no row. The reply's end writes what it read and left."""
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


def test_with_long_term_memory_off_the_tool_still_reads_a_skill(house: Path) -> None:
    WorkspacePreferencesRuntime(house).change(lambda p: setattr(p.memory, "enabled", False))
    assert SkillReadTool().execute(skill="About you", workspace_path=house) == FIRST_READ


def test_a_wake_reads_a_skill_in_its_own_words_and_has_no_leaving(house: Path) -> None:
    from types import SimpleNamespace

    from hirocli.runtime import agent_manager as am
    from hirocli.tools.langchain_adapter import HIRO_TOOL

    registry_ = ToolRegistry()
    registry_.register_all(all_tools())
    mgr = am.AgentManager(SimpleNamespace(workspace_path=house, preferences=None),
                          SimpleNamespace(graph_subscriber=None, enqueue_outbound=None))
    mgr._tool_registry = registry_
    (tool,) = mgr._wake_tools()
    assert tool.name == "skill_read" and type(tool.metadata[HIRO_TOOL]) is WakeSkillReadTool
    assert tool.description.endswith("A skill you read stays with you for the rest of the conversation.")
    assert "skill_leave" not in tool.description
    with loaded.turn_loads(loaded.TurnLoads(wake=True)):
        assert WakeSkillReadTool().execute(skill="About you", workspace_path=house) == (
            f"Skill: About you. It stays with you for the rest of this conversation.\n\n{ABOUT_YOU_TEXT}")
    mgr._tool_registry = None
    assert mgr._wake_tools() == []


# -- Hiro's tools are the same in every turn --------------------------------------------------------------------------


def test_hiros_tools_are_the_same_in_every_turn(house: Path) -> None:
    registry_ = ToolRegistry()
    registry_.register_all(all_tools())
    owner = Acting(person_id="p-owner", name="Michel", user_id=1, owner=True, workspace_path=house)
    on, off = tools_offered(registry_, owner, tools_enabled=True), tools_offered(registry_, owner, tools_enabled=False)
    # Only the owner's agent tools change them (the web is there with them on), never the turn or its conversation
    assert [name for name in on if name not in ("web_open", "web_search")] == off and {"web_open", "web_search"} <= {*on}
    assert on[:3] == ["skill_read", "skill_leave", "look_up"] and on[3:] == sorted(on[3:])
    # the model is bound to the same tools, in the same order, whatever the conversation has loaded
    nodes = _nodes(house)
    assert nodes.bound_for(on) is nodes.bound_for(list(reversed(on)))
    assert SkillReadTool().in_instructions == "" and asyncio.run(SkillReadTool().turn_description()) is None
    assert [type(t) for t in all_tools() if t.name == "skill_read"] == [SkillReadTool]
