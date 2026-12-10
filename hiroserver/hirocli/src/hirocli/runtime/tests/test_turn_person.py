"""What a turn is shown of its person (Hiro Row 1 - Mind B, phase 3, "What Hiro sees").

- Every turn of a person's shows what Hiro knows about them (About you) and what is on their mind (the live
  short-term items and those whose outcome isn't known), kept for that person and that character.
- A closed or expired item is never shown.
- A person's memories are shown only in that person's turns.
- The clock's line says how long ago the person last wrote.
- What changes least comes first: the skills and About you before the clock, what is on the person's mind after it.
- With memory off, a turn shows none of it. Nothing known, nothing shown.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hiro_channel_sdk.models import ContentItem, MessageRouting, UnifiedMessage
from hiro_commons.sqlite import opened
from hiro_commons.timestamps import utc_iso
from hiro_memory.testing import ScriptedChatModel, ai_text

from hirocli.domain import person_memory
from hirocli.domain.conversation_channel import person_conversation
from hirocli.domain.data_store import chat_user_id, data_db_path
from hirocli.domain.message_store import patch_message_metadata, persist_inbound
from hirocli.domain.people import add_person
from hirocli.domain.person_memory import Edits, Fact, FactEdit, Group, Item, ItemEdit
from hirocli.runtime.agent_graph import ChatAgentGraph
from hirocli.runtime.agent_graph.config import ChatGraphConfig
from hirocli.runtime.agent_graph.context_assembly import about_block, now_block, on_mind_block
from hirocli.runtime.agent_graph.nodes import context as context_node
from hirocli.runtime.agent_graph.nodes.context import ContextNodes, last_talked
from hirocli.runtime.chat_writer import PERSON_NAME_METADATA_KEY
from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime
from hirocli.runtime.tests.graph_fakes import FakeMemory, make_agent_services, make_inbound_envelope, run_graph
from hirocli.services.skills import registry

# The house's clock in every test here: Sunday, December 6, 2026, 9:40 PM
NOW = datetime(2026, 12, 6, 21, 40, tzinfo=UTC)
TODAY = "2026-12-06"
WIND_DOWN = "name: Evening wind-down\nwhen: it is late and the person is still up\n\nKeep it short and calm."


@pytest.fixture
def house(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A workspace with no skill, and the clock fixed."""
    monkeypatch.setattr(registry, "BUILT_IN_DIR", tmp_path / "no-built-in")
    monkeypatch.setattr(context_node, "house_now", lambda: NOW)
    return tmp_path


def _person(house: Path, name: str, role: str = "owner") -> tuple[int, int]:
    """A person's chat user and their conversation with Hiro."""
    person = add_person(house, name=name, role_ids=[role])
    user_id = chat_user_id(house, person.person_id, owner=role == "owner")
    return user_id, int(person_conversation(house, user_id).id)


def _says(house: Path, conversation_id: int, msg_id: str, at: datetime) -> None:
    """A message of the person's in the chat, that Hiro ran, written at ``at``."""
    message = UnifiedMessage(
        routing=MessageRouting(id=msg_id, channel="devices", direction="inbound", sender_id="phone-1",
                               metadata={"chat_channel_id": str(conversation_id)}),
        content=[ContentItem(content_type="text", body="hello")])
    pk = asyncio.run(persist_inbound(house, message))
    asyncio.run(patch_message_metadata(house, pk, {"agent": {"status": "completed", "tools": []}}))
    with opened(data_db_path(house)) as conn:
        conn.execute("UPDATE messages SET created_at = ? WHERE id = ?", (utc_iso(at), pk))
        conn.commit()


def _knows(house: Path, user_id: int, character: str = "hiro", *, facts: list[tuple[str, str]] | None = None,
           items: list[ItemEdit] | None = None, day: str = TODAY) -> None:
    """Memory extraction's write, the two memories' one writer."""
    person_memory.apply(house, user_id, character, Edits(
        facts=[FactEdit(group=group, fact=fact) for group, fact in facts or []], items=items or []),
        day=day, today=day, size=30, most_new=10)


def _shown(house: Path, user_id: int, conversation_id: int, current: str = "m-now", *, name: str = "Michel",
           character: str = "hiro", prefs: WorkspacePreferencesRuntime | None = None) -> str:
    """What the turn of the message ``current`` is shown (compose_context)."""
    nodes = ContextNodes(make_agent_services(house, preferences=prefs or WorkspacePreferencesRuntime(house)))
    state = {"chat_channel_id": conversation_id, "inbound_id": current, "data_user_id": user_id,
             "character_id": character, "routing_metadata": {PERSON_NAME_METADATA_KEY: name}}
    return str(asyncio.run(nodes.compose_context_node(state, lambda _e: None))["turn_context"])


def _michel_known(house: Path) -> tuple[int, int]:
    user_id, conversation_id = _person(house, "Michel")
    _knows(house, user_id, facts=[("Work", "Builds his own software projects"), ("Family", "Married to Sara"),
                                  ("Family", "Two kids, Maro and Joe")],
           items=[ItemEdit(kind="coming", what="Blood test results", weight="major", own_date="2026-12-08",
                           matters_until="2026-12-12"),
                  ItemEdit(kind="going_on", what="Repainting the kids' room", matters_until="2026-12-20")])
    return user_id, conversation_id


# -- what every turn of the person's shows ----------------------------------------------------------------------------


def test_a_turn_shows_what_hiro_knows_about_its_person_and_what_is_on_their_mind(house: Path) -> None:
    user_id, conversation_id = _michel_known(house)
    shown = _shown(house, user_id, conversation_id)
    spoken = "Michel: 1 day (Dec 6) · you: not yet"
    assert ("## About Michel\nWhat you know about Michel, from what they told you, each with the days Michel and you "
            "spoke of it. Use it the way a friend would; never list it back.\n"
            f"Work:\n- Builds his own software projects ({spoken})\n"
            f"Family:\n- Married to Sara ({spoken})\n- Two kids, Maro and Joe ({spoken})") in shown
    assert "## On Michel's mind\n" in shown
    assert ("- coming · Tuesday, December 8 (in 2 days) · weighs heavily: Blood test results\n"
            "    Michel spoke of it on 1 day (Dec 6) · you not yet") in shown
    assert "- going on: Repainting the kids' room" in shown


def test_what_changes_least_comes_first(house: Path) -> None:
    """The skills and About you, then the clock, then what is on the person's mind, then what the searches found."""
    (registry.house_dir(house) / "wind_down").mkdir(parents=True)
    (registry.house_dir(house) / "wind_down" / registry.SKILL_FILE).write_text(WIND_DOWN, encoding="utf-8")
    user_id, conversation_id = _michel_known(house)
    shown = _shown(house, user_id, conversation_id)
    marks = ["## Skills", "## About Michel", "Now (the house's time): Sunday, December 6, 2026, 9:40 PM.",
             "## On Michel's mind", "## Knowledge retrieved", "## Memories retrieved"]
    places = [shown.index(mark) for mark in marks]
    assert places == sorted(places)


def test_a_closed_or_expired_item_is_never_shown_and_one_past_its_day_says_its_outcome_isnt_known(house: Path) -> None:
    user_id, conversation_id = _person(house, "Michel")
    _knows(house, user_id, day="2026-12-01", items=[
        ItemEdit(kind="coming", what="The job interview", own_date="2026-12-04", matters_until="2026-12-10"),
        ItemEdit(kind="happened", what="A cold", weight="minor"),  # three days from Dec 1: past by Dec 6
        ItemEdit(kind="going_on", what="The move", matters_until="2026-12-30")])
    the_move = next(i for i in person_memory.items(house, user_id, "hiro", "2026-12-01") if i.what == "The move")
    person_memory.apply(house, user_id, "hiro", Edits(closed_items=[the_move.id]), day=TODAY, today=TODAY, size=30,
                        most_new=10)
    # One more leaves past the size limit: kept as left, like the two over, for the owner to see
    person_memory.apply(house, user_id, "hiro", Edits(items=[
        ItemEdit(kind="going_on", what="The garden", matters_until="2026-12-30")]), day=TODAY, today=TODAY, size=1,
        most_new=10)
    assert {i.what for i in person_memory.over(house, user_id, "hiro", TODAY)} == {
        "A cold", "The move", "The job interview"}
    shown = _shown(house, user_id, conversation_id)
    assert "The garden" in shown
    # Its day passed; the person said it is over; it left past the size limit: none reaches the turn
    assert "A cold" not in shown and "The move" not in shown and "The job interview" not in shown


def test_a_persons_memories_are_shown_only_in_their_own_turns_with_their_own_character(house: Path) -> None:
    user_id, conversation_id = _michel_known(house)
    kid_user, kid_conversation = _person(house, "Joe", role="kid")
    for theirs in (_shown(house, kid_user, kid_conversation, name="Joe"),
                   _shown(house, user_id, conversation_id, character="mira")):  # another character's memories
        assert "## About" not in theirs and "'s mind" not in theirs
        assert "Sara" not in theirs and "Blood test" not in theirs


def test_nothing_known_shows_nothing(house: Path) -> None:
    user_id, conversation_id = _person(house, "Michel")
    shown = _shown(house, user_id, conversation_id)
    assert "## About" not in shown and "'s mind" not in shown
    assert "Now (the house's time): Sunday, December 6, 2026, 9:40 PM.\n" in shown + "\n"  # and no silence to tell


def test_with_memory_off_a_turn_shows_none_of_it(house: Path) -> None:
    user_id, conversation_id = _michel_known(house)
    _says(house, conversation_id, "m-1", NOW - timedelta(days=2))
    prefs = WorkspacePreferencesRuntime(house)
    prefs.change(lambda p: setattr(p.memory, "enabled", False))
    shown = _shown(house, user_id, conversation_id, prefs=prefs)
    assert "## About" not in shown and "'s mind" not in shown and "last talked" not in shown
    assert "Now (the house's time):" in shown


def test_a_turn_with_no_name_for_its_person_still_shows_their_memories(house: Path) -> None:
    user_id, conversation_id = _michel_known(house)
    shown = _shown(house, user_id, conversation_id, name="")
    assert "## About the person\nWhat you know about the person," in shown and "## On the person's mind" in shown


# -- how long since they last talked ----------------------------------------------------------------------------------


def test_the_clocks_line_says_how_long_ago_the_person_last_wrote(house: Path) -> None:
    user_id, conversation_id = _person(house, "Michel")
    _says(house, conversation_id, "m-1", NOW - timedelta(days=2, hours=3))
    _says(house, conversation_id, "m-now", NOW)  # this turn's own message is no earlier talk
    shown = _shown(house, user_id, conversation_id)
    assert "Now (the house's time): Sunday, December 6, 2026, 9:40 PM. You last talked 2 days ago." in shown


@pytest.mark.parametrize(("ago", "words"), [
    (timedelta(seconds=20), "less than a minute ago"), (timedelta(minutes=1), "1 minute ago"),
    (timedelta(minutes=59), "59 minutes ago"), (timedelta(hours=1), "1 hour ago"),
    (timedelta(hours=23, minutes=59), "23 hours ago"), (timedelta(days=1), "1 day ago"),
    (timedelta(days=40), "40 days ago"),
])
def test_how_long_ago_is_said_in_its_largest_whole_unit(ago: timedelta, words: str) -> None:
    assert now_block(NOW, NOW - ago).body.endswith(f"9:40 PM. You last talked {words}.")


def test_what_hiro_sent_on_his_own_is_no_talk_and_a_first_message_has_none() -> None:
    def row(sender: str, at: str) -> dict[str, Any]:
        return {"sender_type": sender, "created_at": at}

    rows = [row("user", "2026-12-04T10:00:00Z"), row("agent", "2026-12-04T10:00:05Z"),
            row("agent", "2026-12-06T08:00:00Z")]  # a reminder Hiro sent this morning
    assert last_talked(rows) == datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    assert last_talked([]) is None and last_talked(rows[1:]) is None
    assert last_talked([row("user", "not a time")]) is None


# -- the blocks' words (pure) ------------------------------------------------------------------------------------------


def test_the_blocks_words() -> None:
    today = date(2026, 12, 30)
    items = [
        Item(id=1, kind="coming", what="The trip to Paris", own_date="2027-01-02", matters_until="2027-01-10"),
        Item(id=2, kind="happened", what="Dinner at Sara's parents", own_date="2026-12-29",
             matters_until="2027-01-02", state=person_memory.OUTCOME_NOT_KNOWN),
        Item(id=3, kind="coming", what="The dentist", weight="minor", own_date="2026-12-30",
             matters_until="2026-12-31"),
        Item(id=4, kind="coming", what="Maro's school play", own_date="2026-12-31", matters_until="2027-01-01"),
    ]
    block = on_mind_block("Michel", items, today)
    assert block is not None and block.heading == "## On Michel's mind"
    assert block.body.splitlines()[1:] == [
        "- coming · Saturday, January 2, 2027 (in 3 days): The trip to Paris",
        "- happened · Tuesday, December 29 (yesterday) · outcome not known: Dinner at Sara's parents",
        "- coming · Wednesday, December 30 (today): The dentist",
        "- coming · Thursday, December 31 (tomorrow): Maro's school play",
    ]
    assert on_mind_block("Michel", [], today) is None
    # a group with no fact has no line, and nothing known is no block
    empty = Group(id=1, name="Work")
    assert about_block("Michel", [empty], today) is None and about_block("Michel", [], today) is None
    known = about_block("Michel", [empty, Group(id=2, name="Health", facts=[Fact(id=1, fact="Allergic to nuts")])],
                        today)
    assert known is not None and known.body.splitlines()[1:] == ["Health:", "- Allergic to nuts"]


def test_each_remembered_thing_shows_both_voices_on_its_own_line() -> None:
    """Who spoke of a thing, on the thing's own line: the person by name, the character as "you" (Mind B, phase 9)."""
    today = date(2026, 12, 18)
    gift = Item(id=1, kind="coming", what="Wife Dina's birthday on the 20th; no idea yet what to get her",
                own_date="2026-12-20", matters_until="2026-12-21", said_on="2026-12-13", last_spoken_of="2026-12-13",
                person_days=1, hiro_first="2026-12-13", hiro_last="2026-12-17", hiro_days=4)
    block = on_mind_block("Sherif", [gift], today)
    assert block is not None and block.body.splitlines()[1:] == [
        "- coming · Sunday, December 20 (in 2 days): Wife Dina's birthday on the 20th; no idea yet what to get her",
        "    Sherif spoke of it on 1 day (Dec 13) · you on 4 days, last Dec 17",
    ]
    wife = Fact(id=2, fact="Wife is Dina", said_on="2026-12-10", last_spoken_of="2026-12-17", person_days=2,
                hiro_first="2026-12-13", hiro_last="2026-12-17", hiro_days=2)
    known = about_block("Sherif", [Group(id=1, name="Family", facts=[wife])], today)
    assert known is not None and known.body.splitlines()[2] == (
        "- Wife is Dina (Sherif: 2 days, last Dec 17 · you: 2 days, last Dec 17)")
    # never spoken of on a day counted (a thing kept before days were counted, with no day): no line
    assert on_mind_block("Sherif", [Item(id=3, kind="going_on", what="Work", matters_until="2026-12-30")],
                         today).body.splitlines()[1:] == ["- going on: Work"]  # type: ignore[union-attr]


# -- a whole turn ------------------------------------------------------------------------------------------------------


class _Heard(ScriptedChatModel):
    """A scripted model that keeps what each call was sent."""

    heard: list[str] = []

    async def _agenerate(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
        self.heard.append("\n".join(str(m.content) for m in messages))
        return await super()._agenerate(messages, *args, **kwargs)


@pytest.mark.asyncio
async def test_in_a_whole_turn_the_model_reads_the_persons_memories_and_the_history_stays_clean(house: Path) -> None:
    user_id, conversation_id = await asyncio.to_thread(_michel_known, house)
    model = _Heard(responses=[ai_text("How are you feeling about Tuesday's results?")], heard=[])
    services = make_agent_services(house, preferences=WorkspacePreferencesRuntime(house), memory=FakeMemory())
    compiled = ChatAgentGraph(services).build(ChatGraphConfig(model=model, tools=[], model_id="fake:model",
                                                              system_prompt="You are Hiro."))
    state = {"inbound_id": "m-1", "chat_channel_id": conversation_id, "thread_id": "t-1", "character_id": "hiro",
             "data_user_id": user_id, "model_id": "fake:model", "request_voice_reply": False,
             "voice_input_allowed": True, "tools_enabled": False, "tools_offered": [], "knowledge_enabled": False,
             "inbound_envelope": make_inbound_envelope(text="hello"),
             "routing_metadata": {PERSON_NAME_METADATA_KEY: "Michel"}, "messages": []}
    final = (await run_graph(compiled, state)).final
    assert final["reply_text"] == "How are you feeling about Tuesday's results?"
    assert "Married to Sara" in model.heard[0] and "weighs heavily: Blood test results" in model.heard[0]
    # what a turn is shown never enters the kept history
    assert not any("Married to Sara" in str(m.content) for m in final["messages"])
