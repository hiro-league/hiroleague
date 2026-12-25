"""The About you skill (Hiro Row 1 - Mind B, phase 7): the first real skill, shipped with the core.

- **Its file** is a skill like any other: its index line, its text. Its status line is every skill's
  (``services/skills/tests/test_status.py``), over the person's About you memory.
- **A question is never asked twice:** a start stamped with the skill opens its question; the person's answer, read
  by memory extraction, ends it and writes the fact, and a refusal closes it for good. Every turn after shows it so.
- **The answer's conversation has the skill in use:** the turn that receives the answer has the skill's text in its
  history, inside the message Hiro started with it.
- **The skill writes nothing:** only the wake's record of a start and memory extraction's edits do.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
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
from hirocli.domain.person_memory import AskEdit, Edits, FactEdit
from hirocli.domain.said import SAID_KEY, STARTED
from hirocli.domain.skill_records import ABOUT_YOU
from hirocli.runtime.agent_graph import chat_history
from hirocli.runtime.agent_graph.nodes.context import ContextNodes
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.runtime.tests.graph_fakes import make_agent_services
from hirocli.services.skills import registry, uses

TODAY = utc_now().astimezone().date().isoformat()


# -- its file -----------------------------------------------------------------------------------------------------------


def _the_skill() -> registry.Skill:
    [skill] = [s for s in registry._read_folder(registry.BUILT_IN_DIR, built_in=True) if s.id == ABOUT_YOU]
    return skill


def test_about_you_ships_with_the_core_as_a_skill() -> None:
    skill = _the_skill()
    assert (skill.name, skill.built_in) == ("About you", True)
    assert skill.when == (
        "keep using this skill from time to time to learn as much as you can about the person, or when they are "
        "telling you about themselves")
    # What Michel asked of it: one question at a time, carried on until the person resists or Hiro has enough
    for said in ("One question", "They resist", "You have enough for now", "Never overdo it",
                 "You save nothing yourself"):
        assert said in skill.text
    # A change of subject alone is no refusal: a talk can be interrupted, and then goes on another day
    assert ('- They resist: a short answer, a joke or a change of subject to get out of it, "why do you ask?". Drop that '
            "question for good and follow them.") in skill.text
    # Written for a reply and a wake (Mind B, phase 12): it ends with the conversation, with no step to put it down
    assert "## As the conversation goes on\n" in skill.text and "## When to leave it\n" in skill.text
    # What to learn about: groups of topics given as examples, which the rules point to
    assert "## What to learn about\n" in skill.text and "never a full list" in skill.text
    for group in ("The basics", "Home and family", "Work and study", "Beliefs and values", "Plans and dreams"):
        assert f"- **{group}:**" in skill.text
    # Films, shows, music and books are the Media skill's
    assert "Media and culture" not in skill.text and skill.keep.startswith("lasting facts about them and their life")
    # A plan for the week is on their mind, not a lasting fact
    assert "what they believe in, their long-term plans, and how they like to be talked to and helped" in skill.keep
    assert skill.text.count('(see "What to learn about")') == 2
    assert "put the skill down" not in skill.text.lower() and "in use" not in skill.text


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


def _hiro_started(house: Path, conversation_id: int, words: str, asking: str, *, hours_ago: float) -> None:
    """A first message Hiro wrote with the About you skill, as delivery saves it, and what its wake kept for the skill."""
    stamp = {"skill": ABOUT_YOU, "skill_name": "About you", "intent": "get to know him", "asks": asking, "why": "a quiet evening"}
    at = utc_now() - timedelta(hours=hours_ago)
    _sync_save(house, external_id=f"start-{asking}", channel_id=conversation_id, user_id=None, sender_type="agent",
               sender_id="hiro", content_type="text", body=words,
               metadata={SAID_KEY: {"kind": STARTED.name, "by": "hiro", "stamp": stamp}}, created_at=utc_iso(at))
    uses.keep_start(house, f"start-{asking}", timedelta(minutes=120))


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
    _extraction(house, user_id, Edits(facts=[FactEdit(skill="About you", group="Work", fact="Builds his own software")]))

    # Before anything is asked, every turn shows the skill with what is known
    _answers(house, conversation_id, "m-0")
    assert _line(_shown(house, user_id, conversation_id, "m-0")) == (
        "You know 1 thing about them (Work).")

    # Hiro starts with the skill, long before the answer comes
    _hiro_started(house, conversation_id, "By the way, how old are you?", "his age", hours_ago=9)
    _answers(house, conversation_id, "m-1")
    answering = _shown(house, user_id, conversation_id, "m-1")
    # The turn that receives the answer has the skill in use: its text is in the history, at Hiro's start
    assert answering["skills_loaded"] == [ABOUT_YOU]
    history = chat_history.history(house, conversation_id, "m-1", 6, character_id="hiro", quiet=timedelta(minutes=120)).messages
    [started] = [m for m in history if "how old are you?" in str(m.content)]
    assert '[I read my skill "About you" here.' in str(started.content)
    assert "A friend gets to know someone over months" in str(started.content)
    assert "Asked, no answer yet: his age (" in _line(answering)

    # Memory extraction reads the answer: the fact is kept and the question ends. The skill wrote neither.
    [asked] = skill_records.entries(house, user_id, "hiro", ABOUT_YOU, open_only=True)
    _extraction(house, user_id, Edits(facts=[FactEdit(skill="About you", group="Basics", fact="He is 44")],
                                      asks=[AskEdit(id=asked.id, ended="answered")]))
    _answers(house, conversation_id, "m-2")
    after = _shown(house, user_id, conversation_id, "m-2")
    assert "You know 2 things about them (Work, Basics)." in _line(after)
    assert "| He is 44 |" in after["turn_context_after"]  # under About Michel, where the skill tells Hiro to look
    assert [(e.what, e.ended) for e in skill_records.entries(house, user_id, "hiro", ABOUT_YOU)] == [
        ("his age", "answered")]


def test_a_refused_question_stays_closed_in_every_turn_after(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _hiro_started(house, conversation_id, "What do you earn, if I may?", "what he earns", hours_ago=2)
    [asked] = skill_records.entries(house, user_id, "hiro", ABOUT_YOU, open_only=True)
    _extraction(house, user_id, Edits(asks=[AskEdit(id=asked.id, ended="refused")]))
    _answers(house, conversation_id, "m-1")
    assert _line(_shown(house, user_id, conversation_id, "m-1")).startswith(
        "You know nothing about them for this skill yet. Asked and refused, never ask again: what he earns.")


def test_an_unanswered_start_keeps_its_question_waiting_so_the_next_wake_sees_it(house: Path) -> None:
    user_id, conversation_id = _michel(house)
    _hiro_started(house, conversation_id, "What do you do on a free Saturday?", "his weekends", hours_ago=30)
    # A wake has no message of the person's: the same context, with no current message
    assert "Asked, no answer yet: his weekends (" in _line(_shown(house, user_id, conversation_id, ""))
