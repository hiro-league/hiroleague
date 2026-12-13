"""The About you skill (Hiro Row 1 - Mind B, phase 7): the first real skill, shipped with the core.

- **Its file** is a skill like any other: its index line, the name of its status code, its text.
- **Its status line is code:** how much Hiro knows about the person and under which headings (their About you
  memory), the questions that wait for an answer and the ones they refused (the skill's record).
- **A question is never asked twice:** a start stamped with the skill opens its question; the person's answer, read
  by memory extraction, ends it and writes the fact, and a refusal closes it for good. Every turn after shows it so.
- **The answer's conversation has the skill loaded:** the turn that receives the answer has the skill's text in its
  history, inside the message Hiro started with it.
- **The skill writes nothing:** only the wake's record of a start and memory extraction's edits do.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons.timestamps import utc_iso, utc_now

from hirocli.domain import person_memory as pm
from hirocli.domain import skill_records
from hirocli.domain.conversation_channel import person_conversation
from hirocli.domain.data_store import chat_user_id
from hirocli.domain.message_store import _sync_save, persist_inbound
from hirocli.domain.people import add_person
from hirocli.domain.person_memory import AskEdit, Edits, FactEdit, Group
from hirocli.domain.said import SAID_KEY, STARTED
from hirocli.domain.skill_records import ABOUT_YOU, Entry
from hirocli.runtime.agent_graph import chat_history
from hirocli.runtime.agent_graph.nodes.context import ContextNodes
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.runtime.tests.graph_fakes import make_agent_services
from hirocli.services.skills import about_you, registry
from hirocli.services.skills.registry import Standing

TODAY = utc_now().astimezone().date().isoformat()


# -- its file -----------------------------------------------------------------------------------------------------------


def _the_skill() -> registry.Skill:
    [skill] = [s for s in registry._read_folder(registry.BUILT_IN_DIR, built_in=True) if s.id == ABOUT_YOU]
    return skill


def test_about_you_ships_with_the_core_as_a_skill_with_a_status() -> None:
    skill = _the_skill()
    assert (skill.name, skill.built_in, skill.status) == ("About you", True, about_you.STATUS)
    assert skill.when == (
        "keep using this skill from time to time to learn as much as you can about the person, or when they are "
        "telling you about themselves")
    assert registry._STATUS[skill.status] is about_you.status  # its status code is registered with the skills
    # What Michel asked of it: one question at a time, carried on until the person resists or Hiro has enough
    for said in ("One question", "They resist", "You have enough for now", "Never overdo it",
                 "You save nothing yourself"):
        assert said in skill.text
    # Written for a reply and a wake (Mind B, phase 12): it ends with the conversation, with no step to put it down
    assert "## As the conversation goes on\n" in skill.text and "## When to leave it\n" in skill.text
    # What to learn about: groups of topics given as examples, which the rules point to
    assert "## What to learn about\n" in skill.text and "never a full list" in skill.text
    for group in ("The basics", "Home and family", "Work and study", "Beliefs and values", "Plans and dreams"):
        assert f"- **{group}:**" in skill.text
    assert skill.text.count('(see "What to learn about")') == 2
    assert "put the skill down" not in skill.text.lower() and "in use" not in skill.text


# -- its status line ----------------------------------------------------------------------------------------------------


def _entry(n: int, what: str, ended: str = "", at: datetime | None = None) -> Entry:
    return Entry(id=n, user_id=1, character_id="hiro", skill=ABOUT_YOU, what=what,
                 started_at=utc_iso(at or datetime(2026, 12, 3, 12, 0, tzinfo=UTC)), ended=ended,
                 ended_at="" if not ended else "x")


def _group(name: str, *facts: str) -> Group:
    return Group(id=1, name=name, facts=[pm.Fact(id=i, fact=f) for i, f in enumerate(facts, 1)])


def test_the_status_says_what_is_known_what_waits_and_what_was_refused() -> None:
    assert about_you.status(Standing()) == "You know nothing about them yet."
    known = [_group("Work", "builds software", "works from home"), _group("Family", "two kids"), _group("Empty")]
    assert about_you.status(Standing(about=known)) == (
        "You know 3 things about them (Work, Family).")
    asked_on = datetime(2026, 12, 3, 12, 0, tzinfo=UTC).astimezone()
    record = [_entry(1, "his age"), _entry(2, "his work", "answered"), _entry(3, "what he earns", "refused"),
              _entry(4, "his weekends")]
    assert about_you.status(Standing(record=record, about=[_group("Work", "builds software")])) == (
        f"You know 1 thing about them (Work). Asked, no answer yet: his age ({asked_on.strftime('%B')} "
        f"{asked_on.day}); his weekends ({asked_on.strftime('%B')} {asked_on.day}). "
        "Asked and refused, never ask again: what he earns.")
    # An answered question isn't listed: what they said is a fact


def test_a_question_whose_time_cant_be_read_is_listed_without_its_day() -> None:
    broken = Entry(id=1, user_id=1, character_id="hiro", skill=ABOUT_YOU, what="his age", started_at="", ended="",
                   ended_at="")
    assert "Asked, no answer yet: his age." in about_you.status(Standing(record=[broken]))


# -- through a conversation Hiro started --------------------------------------------------------------------------------


@pytest.fixture
def house(tmp_path: Path) -> Path:
    """A house with memory on (the skills follow it) and the core's own skills."""
    WorkspacePreferencesRuntime(tmp_path).update_many({"memory.enabled": True})
    return tmp_path


def _michel(house: Path) -> tuple[int, int]:
    person = add_person(house, name="Michel", role_ids=["owner"])
    user_id = chat_user_id(house, person.person_id, owner=True)
    return user_id, int(person_conversation(house, user_id).id)


def _hiro_started(house: Path, conversation_id: int, user_id: int, words: str, asking: str, *, hours_ago: float) -> None:
    """A first message Hiro wrote with the About you skill, as delivery saves it, and the start its wake kept."""
    stamp = {"skill": ABOUT_YOU, "skill_name": "About you", "intent": asking, "why": "a quiet evening"}
    at = utc_now() - timedelta(hours=hours_ago)
    _sync_save(house, external_id=f"start-{asking}", channel_id=conversation_id, user_id=None, sender_type="agent",
               sender_id="hiro", content_type="text", body=words,
               metadata={SAID_KEY: {"kind": STARTED.name, "by": "hiro", "stamp": stamp}}, created_at=utc_iso(at))
    skill_records.start(house, user_id, "hiro", ABOUT_YOU, asking, at=at)


def _answers(house: Path, conversation_id: int, msg_id: str) -> None:
    message = UnifiedMessage(
        routing=MessageRouting(id=msg_id, channel="devices", direction="inbound", sender_id="phone-1",
                               metadata={"chat_channel_id": str(conversation_id)}),
        content=[ContentItem(content_type="text", body="hello")])
    asyncio.run(persist_inbound(house, message))


def _shown(house: Path, user_id: int, conversation_id: int, current: str) -> dict[str, Any]:
    """What the turn of the message ``current`` is shown."""
    context = ContextNodes(make_agent_services(house, preferences=WorkspacePreferencesRuntime(house)))
    state = {"chat_channel_id": conversation_id, "inbound_id": current, "data_user_id": user_id, "character_id": "hiro"}
    return asyncio.run(context.compose_context_node(state, lambda _e: None))


def _line(shown: dict[str, Any]) -> str:
    """The About you skill's status, as its row in the skills list shows it."""
    [line] = [row for row in shown["turn_context_after"].splitlines() if row.startswith("| About you |")]
    return line.split(" | ")[2]


def _extraction(house: Path, user_id: int, edits: Edits) -> None:
    pm.apply(house, user_id, "hiro", edits, day=TODAY, today=TODAY, size=30, most_new=5)


def test_a_question_hiro_asked_is_kept_answered_and_never_comes_back(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _extraction(house, user_id, Edits(facts=[FactEdit(group="Work", fact="Builds his own software")]))

    # Before anything is asked, every turn shows the skill with what is known
    _answers(house, conversation_id, "m-0")
    assert _line(_shown(house, user_id, conversation_id, "m-0")) == (
        "You know 1 thing about them (Work).")

    # Hiro starts with the skill, long before the answer comes
    _hiro_started(house, conversation_id, user_id, "By the way, how old are you?", "his age", hours_ago=9)
    _answers(house, conversation_id, "m-1")
    answering = _shown(house, user_id, conversation_id, "m-1")
    # The turn that receives the answer has the skill loaded: its text is in the history, at Hiro's start
    assert answering["skills_loaded"] == [ABOUT_YOU]
    history = chat_history.history(house, conversation_id, "m-1", 6, quiet=timedelta(minutes=120))
    [started] = [m for m in history if "how old are you?" in str(m.content)]
    assert '[I read my skill "About you" here.' in str(started.content)
    assert "A friend gets to know someone over months" in str(started.content)
    assert "Asked, no answer yet: his age (" in _line(answering)

    # Memory extraction reads the answer: the fact is kept and the question ends. The skill wrote neither.
    [asked] = skill_records.entries(house, user_id, "hiro", ABOUT_YOU, open_only=True)
    _extraction(house, user_id, Edits(facts=[FactEdit(group="Basics", fact="He is 44")],
                                      asks=[AskEdit(id=asked.id, ended="answered")]))
    _answers(house, conversation_id, "m-2")
    after = _shown(house, user_id, conversation_id, "m-2")
    assert _line(after).endswith("You know 2 things about them (Work, Basics).")
    assert "| He is 44 |" in after["turn_context_after"]  # under About Michel, where the skill tells Hiro to look
    assert [(e.what, e.ended) for e in skill_records.entries(house, user_id, "hiro", ABOUT_YOU)] == [
        ("his age", "answered")]


def test_a_refused_question_stays_closed_in_every_turn_after(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _hiro_started(house, conversation_id, user_id, "What do you earn, if I may?", "what he earns", hours_ago=2)
    [asked] = skill_records.entries(house, user_id, "hiro", ABOUT_YOU, open_only=True)
    _extraction(house, user_id, Edits(asks=[AskEdit(id=asked.id, ended="refused")]))
    _answers(house, conversation_id, "m-1")
    assert _line(_shown(house, user_id, conversation_id, "m-1")).endswith(
        "You know nothing about them yet. Asked and refused, never ask again: what he earns.")


def test_an_unanswered_start_keeps_its_question_waiting_so_the_next_wake_sees_it(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _hiro_started(house, conversation_id, user_id, "What do you do on a free Saturday?", "his weekends", hours_ago=30)
    # A wake has no message of the person's: the same context, with no current message
    assert "Asked, no answer yet: his weekends (" in _line(_shown(house, user_id, conversation_id, ""))
