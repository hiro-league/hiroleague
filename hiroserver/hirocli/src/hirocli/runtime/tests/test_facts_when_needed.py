"""Facts only when needed (the harness plan, phase 3), in whole turns of the chat graph with a scripted model.

- A reply shows what Hiro knows for a skill only while that skill is in use in its chat; the reply that takes it up
  gets its facts with its text, and nothing already sent to the model changes.
- ``look_up`` opens a heading outside its skill, or the earlier part of a long conversation, for that turn: a later
  turn reads what it asked for, never what it found.
- A skill that is off, or whose file is gone, shows its facts nowhere: they stay kept.
- A person reaches only their own facts and their own conversation; a look up never opens a conversation that ended.
- A wake shows every skill's facts, and looks nothing up.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import parse_iso8601_utc, utc_iso, utc_now
from hiro_memory.testing import ScriptedChatModel, ai_text, ai_tool_call

from hirocli.domain import person_memory
from hirocli.domain.conversation_channel import person_conversation
from hirocli.domain.data_store import chat_user_id, data_db_path
from hirocli.domain.message_store import _sync_save, persist_inbound
from hirocli.domain.people import add_person
from hirocli.domain.person_memory import Edits, FactEdit
from hirocli.domain.said import SAID_KEY, STARTED
from hirocli.runtime import agent_manager as am
from hirocli.runtime.agent_graph import ChatAgentGraph, chat_history
from hirocli.runtime.agent_graph.config import ChatGraphConfig
from hirocli.runtime.agent_graph.events import GRAPH_TOOL_COMPLETED
from hirocli.runtime.agent_graph.nodes import context as context_nodes
from hirocli.runtime.agent_graph.nodes.context import ContextNodes
from hirocli.runtime.agent_graph.turn_scope import TurnScope
from hirocli.runtime.chat_writer import PERSON_NAME_METADATA_KEY
from hirocli.runtime.graph_event_subscriber import GraphEventSubscriber
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.runtime.tests.graph_fakes import FakeMemory, make_agent_services, make_inbound_envelope, run_graph
from hirocli.services.skills import registry
from hirocli.tools import all_tools
from hirocli.tools.langchain_adapter import to_langchain
from hirocli.tools.look_up import LookUpTool
from hirocli.tools.registry import ToolRegistry
from hirocli.tools.rights import Acting

ABOUT_YOU = "name: About you\nwhen: getting to know them\nkeep: lasting facts\n\nAsk one thing."
MEDIA = "name: Media\nwhen: talking about films\nkeep: films they saw\n\nSuggest from their taste."
GARDEN = "name: Garden\nwhen: talking about plants\nkeep: what they grow\n\nHelp them with their plants."
_HOW = "What you know about Michel, from what Michel told you, grouped by subject."


class _Heard(ScriptedChatModel):
    """A scripted model that keeps what each call was sent."""

    heard: list[list[str]] = []

    async def _agenerate(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
        self.heard.append([str(m.content) for m in messages])
        return await super()._agenerate(messages, *args, **kwargs)


@dataclass
class Turn:
    """One whole turn: what each model call was sent, the tools' answers, and the reply's context."""

    calls: list[list[str]]
    answers: list[str]
    before: str
    after: str


@dataclass
class Chat:
    """One person's chat with Hiro."""

    house: Path
    name: str
    user_id: int
    conversation: int
    owner: bool = True
    turns: int = 0
    scripts: list[Any] = field(default_factory=list)

    def turn(self, *calls: tuple[str, dict[str, Any]], says: str = "hello", replies: str = "Sure.") -> Turn:
        """The person writes, Hiro makes ``calls`` one after the other and replies, as a real turn runs."""
        return asyncio.run(self._turn(calls, says, replies))

    async def _turn(self, calls: Sequence[tuple[str, dict[str, Any]]], says: str, replies: str) -> Turn:
        self.turns += 1
        msg_id = f"{self.name}-{self.conversation}-{self.turns}"
        inbound = UnifiedMessage(
            routing=MessageRouting(id=msg_id, channel="devices", direction="inbound", sender_id="phone-1",
                                   metadata={"chat_channel_id": str(self.conversation)}),
            content=[ContentItem(content_type="text", body=says)])
        pk = await persist_inbound(self.house, inbound)
        prefs = WorkspacePreferencesRuntime(self.house)
        services = make_agent_services(self.house, preferences=prefs, memory=FakeMemory())
        tools = ToolRegistry()
        tools.register_all(all_tools())
        acting = Acting(person_id=f"p-{self.name}", name=self.name, user_id=self.user_id, owner=self.owner,
                        workspace_path=self.house, roles={} if self.owner else {"kid": ["assistant.talk"]})
        offered = am.tools_offered(tools, acting, False, prefs.current.chat.tools_off)
        model = _Heard(responses=[*(ai_tool_call(n, a) for n, a in calls), ai_text(replies)], heard=[])
        compiled = ChatAgentGraph(services).build(ChatGraphConfig(
            model=model, model_id="fake:model", tools=[to_langchain(t) for t in tools.hiro_tools()],
            system_prompt="You are Hiro."))
        state = {"inbound_id": msg_id, "chat_channel_id": self.conversation, "thread_id": f"t-{msg_id}",
                 "character_id": "hiro", "data_user_id": self.user_id, "model_id": "fake:model",
                 "request_voice_reply": False, "voice_input_allowed": True, "tools_enabled": False,
                 "tools_offered": offered, "tool_lines": am.turn_tool_lines(tools, offered), "max_tool_rounds": 6,
                 "knowledge_enabled": False, "inbound_envelope": make_inbound_envelope(text=says),
                 "routing_metadata": {PERSON_NAME_METADATA_KEY: self.name}, "messages": []}
        async with asyncio.timeout(60) as deadline:
            scope = TurnScope(sink=None, run_id=msg_id, person_id=acting.person_id, acting=acting, deadline=deadline,
                              chat_channel_id=self.conversation, character_id="hiro", inbound_id=msg_id).begin()
            try:
                result = await run_graph(compiled, state)
            finally:
                scope.end()
        kept = GraphEventSubscriber(ctx=SimpleNamespace(workspace_path=self.house, device_names=None),  # type: ignore[arg-type]
                                    emit_outbound=_nowhere)
        kept.begin_run(inbound, pk)
        for event in result.events:
            if event.get("event") == GRAPH_TOOL_COMPLETED:
                await kept.dispatch(inbound, GRAPH_TOOL_COMPLETED, event.get("payload") or event)
        await asyncio.to_thread(self._keep, f"r-{msg_id}", replies, {"kind": "reply", "by": "turn"}, msg_id)
        manager = am.AgentManager(SimpleNamespace(workspace_path=self.house, preferences=None),  # type: ignore[arg-type]
                                  SimpleNamespace(graph_subscriber=None, enqueue_outbound=None))  # type: ignore[arg-type]
        await manager._keep_skills(msg_id, "hiro", scope.skills)
        final = result.final
        return Turn(calls=model.heard, before=final["turn_context"], after=final["turn_context_after"],
                    answers=[str(m.content) for m in final["messages"] if getattr(m, "tool_call_id", "")])

    def _keep(self, message_id: str, words: str, said: dict[str, Any], answers: str = "") -> None:
        _sync_save(self.house, external_id=message_id, channel_id=self.conversation, user_id=None, sender_type="agent",
                   sender_id="hiro", content_type="text", body=words,
                   metadata={SAID_KEY: said, **({"in_reply_to": answers} if answers else {})}, created_at=utc_iso(utc_now()))

    def knows(self, skill: str, heading: str, *facts: str, day: str = "2026-12-01") -> None:
        """Memory extraction's write, the facts' one writer."""
        person_memory.apply(self.house, self.user_id, "hiro", Edits(
            facts=[FactEdit(skill="", group=heading, fact=fact) for fact in facts]), fact_skill=lambda _n, _e: skill,
            day=day, today=day, size=30, most_new=200)

    def pauses(self, minutes: int = 6) -> None:
        """The person writes nothing for ``minutes``: everything said so far was said that much earlier. After more
        than 5, the next turn's history starts from the setting's latest messages again."""
        with opened(data_db_path(self.house)) as conn:
            rows = conn.execute("SELECT id, created_at FROM messages WHERE channel_id = ?", (self.conversation,)).fetchall()
            conn.executemany("UPDATE messages SET created_at = ? WHERE id = ?",
                             [(utc_iso(parse_iso8601_utc(at) - timedelta(minutes=minutes)), row_id) for row_id, at in rows])
            conn.commit()

    def record(self) -> list[dict[str, Any]]:
        """The tools the last message of the person's kept."""
        rows = [r for r in chat_history.read_rows(self.house, self.conversation, "") if r["sender_type"] == "user"]
        return rows[-1]["metadata"]["agent"]["tools"]


async def _nowhere(_msg: UnifiedMessage) -> None:
    return


def _skill(house: Path, skill_id: str, text: str) -> None:
    (registry.house_dir(house) / skill_id).mkdir(parents=True, exist_ok=True)
    (registry.house_dir(house) / skill_id / registry.SKILL_FILE).write_text(text, encoding="utf-8")


@pytest.fixture
def house(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A house with two skills, and a history of the last four messages."""
    monkeypatch.setattr(registry, "BUILT_IN_DIR", tmp_path / "no-built-in")
    _skill(tmp_path, "about_you", ABOUT_YOU)
    _skill(tmp_path, "media", MEDIA)
    _prefs(tmp_path, max_messages=4)
    return tmp_path


def _prefs(house: Path, **chat: Any) -> None:
    WorkspacePreferencesRuntime(house).change(lambda p: [setattr(p.chat, k, v) for k, v in chat.items()])


def _chat(house: Path, name: str = "Michel", role: str = "owner") -> Chat:
    person = add_person(house, name=name, role_ids=[role])
    user_id = chat_user_id(house, person.person_id, owner=role == "owner")
    return Chat(house, name, user_id, int(person_conversation(house, user_id).id), owner=role == "owner")


@pytest.fixture
def michel(house: Path) -> Chat:
    chat = _chat(house)
    chat.knows("about_you", "Family", "Married to Sara", "Two kids")
    chat.knows("media", "Films", "Loves Arrival")
    return chat


def _read(skill: str) -> tuple[str, dict[str, Any]]:
    return "skill_read", {"skill": skill}


def _leave(skill: str) -> tuple[str, dict[str, Any]]:
    return "skill_leave", {"skill": skill, "why": "lost_interest", "where": "somewhere"}


def _look(*headings: str, words: str = "") -> tuple[str, dict[str, Any]]:
    return "look_up", {"headings": list(headings), **({"words": words} if words else {})}


# -- the facts follow the skill ----------------------------------------------------------------------------------------


def test_with_no_skill_in_use_a_reply_shows_no_fact_and_says_how_to_read_one(michel: Chat) -> None:
    turn = michel.turn(says="What's the weather?")
    everything = "\n".join(turn.calls[0])
    assert "Sara" not in everything and "Arrival" not in everything and "## About Michel" not in everything
    assert "You know 2 things about them (Family)." in turn.after and "You know 1 thing about them (Films)." in turn.after
    assert ("- Read what you know about the person with look_up when your answer depends on something about them: "
            "outside the skill it belongs to, it isn't in front of you.") in turn.before


def test_the_reply_that_reads_a_skill_gets_its_facts_and_its_context_never_changes(michel: Chat) -> None:
    turn = michel.turn(_read("Media"))
    first, second = turn.calls
    [answer] = turn.answers
    assert answer.startswith(
        f"Skill: Media. It stays with you until you leave it.\n\nSuggest from their taste.\n\n## About Michel\n\n{_HOW}")
    assert "### Films\n\n| Fact | Michel spoke of it | You spoke of it |" in answer
    assert "| Loves Arrival | 1 day (" in answer and "Sara" not in answer
    # The second call holds the first as it was, then the read and its answer
    assert second[:len(first)] == first and second[-1] == answer
    # From the next message on the facts are in the context, while the skill is in use
    after = michel.turn()
    assert "| Loves Arrival |" in after.after and "Sara" not in after.after


def test_two_skills_in_use_each_show_their_facts_and_the_one_left_takes_its_own_away(michel: Chat) -> None:
    michel.knows("about_you", "Films", "Once acted in one")
    michel.turn(_read("Media"), _read("About you"))
    both = michel.turn(_leave("About you"))
    # One name under two skills: each is called by its skill
    assert "### Family" in both.after and "### Media: Films" in both.after and "### About you: Films" in both.after
    one = michel.turn()
    assert "### Films" in one.after and "Loves Arrival" in one.after
    assert "Sara" not in one.after and "acted" not in one.after
    again = michel.turn(_read("About you"))  # taken up again, its facts come back with it
    assert "| Married to Sara |" in again.answers[0]


def test_a_skill_in_use_in_one_chat_shows_no_fact_in_another(michel: Chat) -> None:
    michel.turn(_read("Media"))
    with opened(data_db_path(michel.house)) as conn:
        second = conn.execute("INSERT INTO channels (name, type, character_id, user_id, created_at) "
                              "VALUES ('Second', 'direct', 'hiro', ?, '')", (michel.user_id,)).lastrowid
        conn.commit()
    other = Chat(michel.house, "Michel", michel.user_id, int(second or 0))
    assert "Loves Arrival" not in other.turn().after
    assert "Loves Arrival" in michel.turn().after


def test_a_skill_the_house_added_as_a_text_file_keeps_shows_and_closes_its_facts(michel: Chat) -> None:
    _skill(michel.house, "garden", GARDEN)
    michel.knows("garden", "Plants", "Grows basil")
    assert "basil" not in michel.turn().after
    assert "- Grows basil" in michel.turn(_look("Garden: Plants")).answers[0]
    assert "| Grows basil |" in michel.turn(_read("Garden")).answers[0]
    assert "| Grows basil |" in michel.turn(_leave("Garden")).after
    assert "basil" not in michel.turn().after


@pytest.mark.parametrize("how", ["off", "gone"])
def test_the_facts_of_a_skill_that_is_off_or_gone_are_seen_nowhere_and_stay_kept(michel: Chat, how: str) -> None:
    michel.turn(_read("Media"))
    if how == "off":
        _prefs(michel.house, skills_off=["media"])
    else:
        (registry.house_dir(michel.house) / "media" / registry.SKILL_FILE).unlink()
    turn = michel.turn(_look("Media: Films", "Films"))
    assert "Arrival" not in "\n".join(turn.calls[-1])
    assert turn.answers == ['There is no heading named "Media: Films". The headings: About you: Family.\n\n'
                            'There is no heading named "Films". The headings: About you: Family.']
    assert "Arrival" not in _wake(michel)
    kept = person_memory.about(michel.house, michel.user_id, "hiro")
    assert [f.fact for g in kept if g.skill == "media" for f in g.facts] == ["Loves Arrival"]


# -- a skill that knows more than a turn shows -------------------------------------------------------------------------


def test_a_long_skill_shows_what_was_last_spoken_of_and_a_look_up_reads_the_rest(
        michel: Chat, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hirocli.services.skills.facts.IN_A_REPLY", 3)
    michel.knows("media", "Films", *(f"Saw film {n}" for n in range(1, 6)), day="2026-12-05")
    read = michel.turn(_read("Media"))
    line = "3 more under this heading aren't shown, and `look_up` reads them."
    for shown in (read.answers[0], michel.turn().after):
        assert line in shown and shown.count("| Saw film") == 3 and "Loves Arrival" not in shown
    full = michel.turn(_look("Media: Films")).answers[0]
    assert full.startswith("Films:\n- Loves Arrival\n- Saw film 1\n") and full.count("\n- ") == 6
    assert michel.turn(_look("Media: Films", words="film 4")).answers == ["Films:\n- Saw film 4"]
    # In a turn that isn't offered the look up, nothing points to it
    monkeypatch.setattr(LookUpTool, "available_to_hiro", "never")
    off = michel.turn()
    assert "3 more under this heading aren't shown." in off.after and "look_up" not in off.before + off.after


# -- the earlier part of a long conversation ---------------------------------------------------------------------------


def test_a_long_conversation_says_what_it_leaves_out_and_a_look_up_reads_it(michel: Chat) -> None:
    michel.turn(says="An old talk about boats", replies="Boats!")
    michel.pauses(600)
    michel.turn(says="The venue is in Zamalek", replies="Lovely place.")
    assert "aren't shown" not in michel.turn(says="Sixty guests").before
    michel.turn(says="And a cake")
    michel.pauses()
    turn = michel.turn(_look("This conversation"), _look("This conversation", words="boats"), says="Where was it?")
    [clock] = [line for line in turn.before.splitlines() if line.startswith("Now (the house's time): ")]
    assert "You last talked " in clock and " ago. This conversation began " in clock
    assert clock.endswith(": its first 2 messages aren't shown, and `look_up` reads them.")
    assert "Zamalek" not in "\n".join(turn.calls[0])
    lines = turn.answers[0].splitlines()
    assert lines[0] == "This conversation:" and len(lines) == 3
    assert lines[1].startswith("[") and lines[1].endswith("] Michel: The venue is in Zamalek")
    assert lines[2].endswith("] you: Lovely place.")
    # The conversation that ended is never opened
    assert turn.answers[1] == 'Nothing in the earlier part of this conversation holds "boats".'


def test_a_conversation_longer_than_the_rows_a_turn_reads_is_counted_from_its_start(
        michel: Chat, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chat_history, "_ROWS_READ", 6)
    for n in range(1, 8):
        michel.turn(says=f"Line {n}")
    turn = michel.turn(_look("This conversation", words="Line 1"))
    assert ": its first 10 messages aren't shown, and `look_up` reads them." in turn.before
    assert turn.answers[0].splitlines()[1].endswith("] Michel: Line 1")


def test_one_message_left_out_is_said_as_one(michel: Chat) -> None:
    michel._keep("start-1", "Good morning!", {"kind": STARTED.name, "by": "hiro", "stamp": {}})
    michel.turn()
    michel.turn()
    michel.pauses()
    assert michel.turn().before.count(": its first message isn't shown, and `look_up` reads it.") == 1


@pytest.mark.parametrize("rows_read", [400, 2])
def test_the_whole_stretch_of_a_skill_stays_shown_and_only_what_came_before_it_is_left_out(
        michel: Chat, monkeypatch: pytest.MonkeyPatch, rows_read: int) -> None:
    # 2: the rows read end where the skill was read, and all of them are shown
    monkeypatch.setattr(chat_history, "_ROWS_READ", rows_read)
    michel.turn(says="Before the skill")
    michel.turn(_read("Media"), says="A film?")
    for n in range(4):
        michel.turn(says=f"Film talk {n}")
    turn = michel.turn(_look("This conversation"))
    assert ": its first 2 messages aren't shown" in turn.before
    assert "Before the skill" in turn.answers[0] and "A film?" not in turn.answers[0]
    michel.turn(_leave("Media"))
    # Left, its stretch goes from the history, and the look up reads that too
    assert "Film talk 1" in michel.turn(_look("This conversation")).answers[0]


def test_without_the_look_up_nothing_is_said_of_the_messages_left_out(
        michel: Chat, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(LookUpTool, "available_to_hiro", "never")
    for _ in range(4):
        michel.turn()
    assert "This conversation began" not in michel.turn().before


def test_with_long_term_memory_off_the_facts_and_the_conversation_are_read(michel: Chat) -> None:
    WorkspacePreferencesRuntime(michel.house).change(lambda p: setattr(p.memory, "enabled", False))
    for n in range(4):
        michel.turn(says=f"Line {n}")
    michel.pauses()
    turn = michel.turn(_look("About you: Family", "This conversation"))
    assert turn.answers[0].startswith("Family:\n- Married to Sara\n- Two kids\n\nThis conversation:\n[")
    assert "Line 0" in turn.answers[0] and "its first 4 messages aren't shown" in turn.before


# -- what is kept of a look up, and whose things it reaches ------------------------------------------------------------


def test_a_later_turn_reads_what_was_asked_for_never_what_was_found(michel: Chat, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="SKILLS")
    michel.turn(_look("About you: Family", words="Sara"), replies="Your family, of course.")
    [kept] = michel.record()
    # The record holds what it found, for the owner and the tests that read it
    assert (kept["name"], kept["status"], kept["result"]) == ("look_up", "completed", "Family:\n- Married to Sara")
    assert kept["later"] == "About you: Family (words: Sara)"
    later = "\n".join(michel.turn().calls[0])
    assert "[I used look_up: About you: Family (words: Sara)]\nYour family, of course." in later
    assert "Married to Sara" not in later
    # Its line counts, and says no word of the person's
    [line] = [r.getMessage() for r in caplog.records if "looked up" in r.getMessage()]
    assert "1 thing(s)" in line and "Sara" not in line and "Family" not in line


def test_a_person_reaches_only_their_own_facts_and_their_own_conversation(michel: Chat) -> None:
    for _ in range(4):
        michel.turn(says="My secret plan")
    joe = _chat(michel.house, "Joe", role="kid")
    asked = _look("About you: Family", "This conversation")
    assert joe.turn(asked).answers == [
        "You know nothing about them yet.\n\nAll of this conversation is in front of you."]
    joe.knows("about_you", "Family", "Has a sister, Maro")
    for _ in range(3):
        joe.turn(says="Joe's own line")
    joe.pauses()
    [answer] = joe.turn(asked).answers
    assert "- Has a sister, Maro" in answer and "Joe's own line" in answer
    assert "Sara" not in answer and "secret" not in answer


def test_the_tool_reads_as_approved_and_no_one_but_a_chat_has_it(michel: Chat) -> None:
    tool = LookUpTool()
    assert tool.description == (
        "Read what you know about the person, one heading or several, or the earlier part of this conversation when it "
        "isn't shown. The headings are named in the status of each skill, in your list of skills. While a skill is in "
        "use, what you know for it is in front of you and needs no read, unless a heading says it holds more. Outside it, "
        "read a heading when your reply depends on something about the person. A reply that doesn't depend on them needs "
        "no read.")
    schema = to_langchain(tool).args_schema.model_json_schema()
    assert schema["required"] == ["headings"] and schema["properties"]["headings"]["items"] == {"type": "string"}
    assert schema["properties"]["headings"]["description"] == (
        'The headings to read, each with its skill: "About you: Family"; or "This conversation" for its earlier part')
    assert schema["properties"]["words"]["description"] == (
        "For a heading that holds a lot, or for this conversation: words to look for in it. Empty reads all of it, up to "
        "a set length")
    assert tool.surfaces == frozenset()
    # Outside a turn it reaches nobody's
    assert tool.execute(headings=["About you: Family"], workspace_path=michel.house).text == (
        "You know nothing about them yet.")


# -- a wake -------------------------------------------------------------------------------------------------------------


def _wake(chat: Chat) -> str:
    """What a wake is shown of the person and the skills."""
    nodes = ContextNodes(make_agent_services(chat.house, preferences=WorkspacePreferencesRuntime(chat.house)), wake=True)
    state = {"chat_channel_id": chat.conversation, "data_user_id": chat.user_id, "character_id": "hiro",
             "tools_offered": ["skill_read"], "routing_metadata": {PERSON_NAME_METADATA_KEY: chat.name}}
    out = asyncio.run(nodes.compose_context_node(state, lambda _e: None))
    shown = str(out["messages"][0].content)
    # Its record holds the same facts
    assert all(f.split(" (")[0] in shown for g in out["turn_shown"]["about"] for f in g["facts"])
    return shown


def test_a_wake_shows_every_skills_facts_whole_and_has_no_look_up(michel: Chat, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hirocli.services.skills.facts.IN_A_REPLY", 1)
    shown = _wake(michel)
    assert all(fact in shown for fact in ("Married to Sara", "Two kids", "Loves Arrival"))
    assert "look_up" not in shown and "more under this heading" not in shown
    assert context_nodes.loaded.current() is None
