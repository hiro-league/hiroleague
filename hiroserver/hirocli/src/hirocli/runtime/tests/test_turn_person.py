"""What a turn is shown of its person (Hiro Row 1 - Mind B, phase 3, "What Hiro sees").

- A turn whose conversation has a skill in use shows what Hiro knows about the person for it (the harness plan, phase
  3: ``test_facts_when_needed.py``), and every turn their recent events (the live short-term items and those whose
  outcome isn't known), kept for that person and that character, as the tables a wake's prompt reads.
- A closed or expired item is never shown.
- A person's memories are shown only in that person's turns.
- The clock's line says how long ago the person last wrote; it is the first line under "## Replying".
- A reply's message comes in the agreed order (Mind B, phase 15): Objective, Replying, Manners, Using what you are
  given, the person's message, what the searches found, About the person, Recent events, Skills.
- Nothing known, nothing shown. With long-term memory off, a turn shows all of it: none of it is in the memory graph.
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
from langchain_core.messages import HumanMessage

from hirocli.domain import person_memory, skill_uses
from hirocli.domain.conversation_channel import person_conversation
from hirocli.domain.data_store import chat_user_id, data_db_path
from hirocli.domain.message_store import patch_message_metadata, persist_inbound
from hirocli.domain.people import add_person
from hirocli.domain.person_memory import Edits, Fact, FactEdit, Item, ItemEdit
from hirocli.runtime.agent_graph import ChatAgentGraph, chat_history
from hirocli.runtime.agent_graph.config import ChatGraphConfig
from hirocli.runtime.agent_graph.context_assembly import (
    fact_line,
    item_line,
    now_line,
    with_clock,
    with_manners,
)
from hirocli.runtime.agent_graph.nodes import context as context_node
from hirocli.runtime.agent_graph.nodes.call_model_support import enrich_last_human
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
        facts=[FactEdit(skill="About you", group=group, fact=fact) for group, fact in facts or []], items=items or []),
        day=day, today=day, size=30, most_new=10)


def _shown(house: Path, user_id: int, conversation_id: int, current: str = "m-now", *, name: str = "Michel",
           character: str = "hiro", prefs: WorkspacePreferencesRuntime | None = None) -> str:
    """What the turn of the message ``current`` is shown: the reply's last message, as the model reads it
    (compose_context, then call_model's splice around the person's words, "hello")."""
    nodes = ContextNodes(make_agent_services(house, preferences=prefs or WorkspacePreferencesRuntime(house)))
    state = {"chat_channel_id": conversation_id, "inbound_id": current, "data_user_id": user_id,
             "character_id": character, "routing_metadata": {PERSON_NAME_METADATA_KEY: name}}
    composed = asyncio.run(nodes.compose_context_node(state, lambda _e: None))
    [message] = enrich_last_human([HumanMessage(content="hello")], composed["turn_context"],
                                  composed["turn_context_after"])
    return str(message.content)


def _a_skill(house: Path, skill: str = "about_you", name: str = "About you") -> None:
    (registry.house_dir(house) / skill).mkdir(parents=True)
    (registry.house_dir(house) / skill / registry.SKILL_FILE).write_text(
        f"name: {name}\nwhen: always\n\nText.", encoding="utf-8")


def _using(house: Path, conversation_id: int, *skills: str) -> None:
    """The person wrote five minutes ago, and Hiro's reply took ``skills`` up."""
    _says(house, conversation_id, "m-using", NOW - timedelta(minutes=5))
    assert skill_uses.write_reply(house, character_id="hiro", message_id="m-using", read=skills, left={})


def _michel_known(house: Path) -> tuple[int, int]:
    user_id, conversation_id = _person(house, "Michel")
    _knows(house, user_id, facts=[("Work", "Builds his own software projects"), ("Family", "Married to Sara"),
                                  ("Family", "Two kids, Maro and Joe")],
           items=[ItemEdit(kind="coming", what="Blood test results", weight="major", own_date="2026-12-08",
                           matters_until="2026-12-12"),
                  ItemEdit(kind="going_on", what="Repainting the kids' room", matters_until="2026-12-20")])
    return user_id, conversation_id


# -- what every turn of the person's shows ----------------------------------------------------------------------------


def test_a_turn_with_the_skill_in_use_shows_what_hiro_knows_and_the_persons_recent_events(house: Path) -> None:
    _a_skill(house)
    user_id, conversation_id = _michel_known(house)
    _using(house, conversation_id, "about_you")
    shown = _shown(house, user_id, conversation_id)
    head = "| Fact | Michel spoke of it | You spoke of it |\n|---|---|---|\n"
    spoken = "1 day (Dec 6) | not yet |"
    assert ("## About Michel\n\nWhat you know about Michel, from what Michel told you, grouped by subject. Use it the "
            "way a friend would, without listing it back.\n\n"
            f"### Work\n\n{head}| Builds his own software projects | {spoken}\n\n"
            f"### Family\n\n{head}| Married to Sara | {spoken}\n| Two kids, Maro and Joe | {spoken}") in shown
    # The opening is followed directly by the table: the clock's line is under "## Replying"
    assert ("## Recent events\n\nWhat Michel has going on these days: things that fade once they are over (an exam, a "
            "trip, a worry). The last spoken of comes first.\n\n"
            "| Event | Kind | Its day | Note | Michel spoke of it | You spoke of it |\n|---|---|---|---|---|---|\n") in shown
    assert f"| Blood test results | coming | Tuesday, December 8 (in 2 days) | weighs heavily | {spoken}" in shown
    assert f"| Repainting the kids' room | going on |  |  | {spoken}" in shown
    assert shown.count("Now (the house's time)") == 1


def test_a_turn_shows_the_facts_of_the_skill_in_use_and_each_skills_status_counts_its_own(house: Path) -> None:
    _a_skill(house)
    _a_skill(house, "media", "Media")
    user_id, conversation_id = _michel_known(house)
    _using(house, conversation_id, "media")
    person_memory.apply(house, user_id, "hiro", Edits(facts=[FactEdit(skill="", group="Films", fact="Loved Severance")]),
                        fact_skill=lambda _named, _else: "media", day=TODAY, today=TODAY, size=30, most_new=10)
    shown = _shown(house, user_id, conversation_id)
    assert "### Films" in shown and "| Loved Severance |" in shown
    assert "Married to Sara" not in shown and "### Family" not in shown  # About you isn't in use
    rows = {line.split(" | ")[0].removeprefix("| "): line for line in shown.splitlines() if line.startswith("| ")}
    assert "You know 3 things about them (Work, Family)." in rows["About you"]
    assert "You know 1 thing about them (Films)." in rows["Media"]


def test_a_replys_message_comes_in_the_agreed_order_with_its_manners(house: Path) -> None:
    """The instructions, the person's message, what the searches found, then the person and the skills (Mind B,
    phase 15: Michel's order and words)."""
    (registry.house_dir(house) / "wind_down").mkdir(parents=True)
    (registry.house_dir(house) / "wind_down" / registry.SKILL_FILE).write_text(WIND_DOWN, encoding="utf-8")
    _a_skill(house)
    user_id, conversation_id = _michel_known(house)
    _using(house, conversation_id, "about_you")
    shown = _shown(house, user_id, conversation_id)
    marks = ["## Objective", "## Replying", "Now (the house's time): Sunday, December 6, 2026, 9:40 PM.",
             "- **Michel leads:**", "- **An emoji on Michel's message:**", "- **A skill in use carries on:**", "## Manners",
             "## Using what you are given", "## Output format", "## Last User Message",
             "## Knowledge retrieved", "## Memories retrieved", "## About Michel", "## Recent events", "| Event |",
             "## Skills"]
    places = [shown.index(mark) for mark in marks]
    assert places == sorted(places) and shown.startswith("## Objective\n\nYou are Michel's companion and friend, ")
    assert ("## Replying\n\nNow (the house's time): Sunday, December 6, 2026, 9:40 PM. You last talked 5 minutes "
            "ago.\n\n- **Michel leads:** when Michel asks something or chooses what to talk about, that is what "
            "matters to Michel now: reply to it.\n- **An emoji on Michel's message:** you can put one there") in shown
    assert "\n- **A skill in use carries on:** About you is in use" in shown
    assert "## Last User Message\n\nhello\n\n## Knowledge retrieved\n\n(none for this message)" in shown
    assert (
        "## Manners\n\n"
        "- **A question or an offer Michel didn't answer is dropped:** Michel wrote about something else, or didn't "
        "write back. Go on with what Michel says or with something new, and don't ask or offer it again, in other words "
        "either. What Michel was deciding or about to do is another matter: ask how it turned out.\n"
        "- **A plan or a remark comes from you once:** one that keeps coming back wears thin. The conversation "
        "shows what you said, and \"You spoke of it\" shows the days you took a thing up. Take it up again when Michel "
        "does, or once its day has come: that day, or after it to hear how it went.\n"
        "- **You joke about a thing once:** another joke about it feels like the same one, in new words too. The "
        "conversation shows what you have joked about. When the thing comes up again, answer what Michel says about it, "
        "and join in when Michel is the one joking.\n"
        "- **What Michel doesn't feel like doing is Michel's to speak of:** a grumble is over once it is said, and a "
        "question about it only brings the chore back.\n"
        "- **Michel runs Michel's own day:** when to sleep, to rest or to end a talk is Michel's to say. The hour, and "
        "what you know of Michel's routine, are for understanding Michel.\n"
        "- **A worry comes first:** when Michel is worried or having a hard day, stay with that. Unrelated questions "
        "and jokes wait.\n"
        "- **What each person tells you stays with that person:** you talk with the others in Michel's house too, "
        "each in a conversation of their own. When Michel asks what one of them told you, say that it is theirs to "
        "tell, the way you keep what Michel tells you.\n\n## Using what you are given\n\n"
    ) in shown
    assert "{name}" not in shown and "{manners}" not in shown
    assert ("## Skills\n\nThis is a list of skills to help you in the conversation with Michel. Read a skill with "
            "`skill_read` before you use it: it stays with you until you leave it with `skill_leave`. A skill you left "
            "says in its status where it stopped.\n\n"
            "| Skill | When it applies | Status | Last used |\n|---|---|---|---|\n| About you |") in shown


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
    _a_skill(house)
    user_id, conversation_id = _michel_known(house)
    _using(house, conversation_id, "about_you")
    kid_user, kid_conversation = _person(house, "Joe", role="kid")
    assert "Sara" in _shown(house, user_id, conversation_id)
    for theirs in (_shown(house, kid_user, kid_conversation, name="Joe"),
                   _shown(house, user_id, conversation_id, character="mira")):  # another character's memories
        assert "## About" not in theirs and "## Recent events" not in theirs
        assert "Sara" not in theirs and "Blood test" not in theirs


def test_nothing_known_shows_nothing(house: Path) -> None:
    user_id, conversation_id = _person(house, "Michel")
    shown = _shown(house, user_id, conversation_id)
    assert "## About" not in shown and "## Recent events" not in shown
    # The clock's line is there whether or not the person has recent events, with no silence to tell
    assert "## Replying\n\nNow (the house's time): Sunday, December 6, 2026, 9:40 PM.\n\n- **Michel leads:**" in shown


def test_with_long_term_memory_off_a_turn_shows_the_same(house: Path) -> None:
    _a_skill(house)
    user_id, conversation_id = _michel_known(house)
    _using(house, conversation_id, "about_you")
    prefs = WorkspacePreferencesRuntime(house)
    prefs.change(lambda p: setattr(p.memory, "enabled", True))
    on = _shown(house, user_id, conversation_id, prefs=prefs)
    prefs.change(lambda p: setattr(p.memory, "enabled", False))
    off = _shown(house, user_id, conversation_id, prefs=prefs)
    assert "## About Michel" in off and "What Michel has going on these days" in off
    assert off == on


def test_a_turn_with_no_name_for_its_person_still_shows_their_memories(house: Path) -> None:
    _a_skill(house)
    user_id, conversation_id = _michel_known(house)
    _using(house, conversation_id, "about_you")
    shown = _shown(house, user_id, conversation_id, name="")
    assert "## About the person\n\nWhat you know about the person," in shown
    assert "What the person has going on these days" in shown and "You are the person's companion" in shown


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
    assert now_line(NOW, NOW - ago).endswith(f"9:40 PM. You last talked {words}.")


def test_what_hiro_sent_on_his_own_is_no_talk_and_a_first_message_has_none() -> None:
    def row(sender: str, at: str) -> dict[str, Any]:
        return {"sender_type": sender, "created_at": at}

    rows = [row("user", "2026-12-04T10:00:00Z"), row("agent", "2026-12-04T10:00:05Z"),
            row("agent", "2026-12-06T08:00:00Z")]  # a reminder Hiro sent this morning
    assert last_talked(rows) == datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    assert last_talked([]) is None and last_talked(rows[1:]) is None
    assert last_talked([row("user", "not a time")]) is None


def test_an_owners_instructions_with_no_replying_section_still_get_the_time() -> None:
    clock = "Now (the house's time): Sunday."
    assert with_clock("## Replying\n\n- one\n\n## Manners\n\n- two", clock) == (
        f"## Replying\n\n{clock}\n\n- one\n\n## Manners\n\n- two")
    assert with_clock("## Objective\n\nBe kind.\n\n## Replying", clock) == (
        f"## Objective\n\nBe kind.\n\n## Replying\n\n{clock}")
    # no such heading: the line closes the owner's text; no text at all: the line alone
    assert with_clock("Be brief.", clock) == f"Be brief.\n\n{clock}"
    assert with_clock("", clock) == clock and with_clock("Be brief.", "") == "Be brief."


def test_a_reply_on_an_owners_own_instructions_reads_the_time_at_their_end(house: Path) -> None:
    user_id, conversation_id = _person(house, "Michel")
    prefs = WorkspacePreferencesRuntime(house)
    prefs.change(lambda p: (setattr(p.chat, "instructions", "Be brief with {name}."),
                            setattr(p.chat, "manners", "Be polite to {name}.")))
    shown = _shown(house, user_id, conversation_id, prefs=prefs)
    # It holds no place for the manners: they come at its end, then the time
    assert shown.startswith("Be brief with Michel.\n\nBe polite to Michel.\n\nNow (the house's time): Sunday, December 6, 2026, 9:40 PM.\n\n"
                            "## Output format\n\nAnswer with this form only:")


def test_the_manners_take_the_place_a_prompt_holds_for_them_or_its_end() -> None:
    prompt = "## Replying\n\n- one\n\n{manners}\n\n## Using\n\n- two"
    assert with_manners(prompt, "## Manners\n\n- kind\n") == (
        "## Replying\n\n- one\n\n## Manners\n\n- kind\n\n## Using\n\n- two")
    # An owner's own text saved without the place keeps its words
    assert with_manners("Be brief.\n", "- kind") == "Be brief.\n\n- kind"
    # Manners the owner cleared: the place goes, and leaves no gap
    assert with_manners(prompt, " ") == "## Replying\n\n- one\n\n## Using\n\n- two"
    assert with_manners("Be brief.", "") == "Be brief." and with_manners("", "- kind") == "- kind"


def test_an_event_that_happened_reads_with_no_outcome_to_ask_about(house: Path) -> None:
    user_id, conversation_id = _person(house, "Michel")
    _knows(house, user_id, day="2026-12-05", items=[
        ItemEdit(kind="coming", what="The job interview", own_date="2026-12-05", matters_until="2026-12-10"),
        ItemEdit(kind="happened", what="Dinner at Sara's parents", own_date="2026-12-04")])
    shown = _shown(house, user_id, conversation_id)
    assert "| The job interview | coming | Saturday, December 5 (yesterday) | outcome not known |" in shown
    assert "| Dinner at Sara's parents | happened | Friday, December 4 (2 days ago) |  |" in shown


# -- a turn's record: each thing on one line (pure) --------------------------------------------------------------------


def test_the_records_lines() -> None:
    today = date(2026, 12, 30)
    items = [
        Item(id=1, kind="coming", what="The trip to Paris", own_date="2027-01-02", matters_until="2027-01-10"),
        Item(id=2, kind="coming", what="Dinner at Sara's parents", own_date="2026-12-29",
             matters_until="2027-01-02", state=person_memory.OUTCOME_NOT_KNOWN),
        Item(id=3, kind="coming", what="The dentist", weight="minor", own_date="2026-12-30",
             matters_until="2026-12-31"),
        Item(id=4, kind="coming", what="Maro's school play", own_date="2026-12-31", matters_until="2027-01-01"),
    ]
    assert [item_line(item, "Michel", today) for item in items] == [
        "- coming · Saturday, January 2, 2027 (in 3 days): The trip to Paris",
        "- coming · Tuesday, December 29 (yesterday) · outcome not known: Dinner at Sara's parents",
        "- coming · Wednesday, December 30 (today): The dentist",
        "- coming · Thursday, December 31 (tomorrow): Maro's school play",
    ]
    assert fact_line(Fact(id=1, fact="Allergic to nuts"), "Michel", today) == "- Allergic to nuts"


def test_each_remembered_thing_shows_both_voices_on_its_own_line() -> None:
    """Who spoke of a thing, on the thing's own line: the person by name, the character as "you" (Mind B, phase 9)."""
    today = date(2026, 12, 18)
    gift = Item(id=1, kind="coming", what="Wife Dina's birthday on the 20th; no idea yet what to get her",
                own_date="2026-12-20", matters_until="2026-12-21", said_on="2026-12-13", last_spoken_of="2026-12-13",
                person_days=1, hiro_first="2026-12-13", hiro_last="2026-12-17", hiro_days=4)
    assert item_line(gift, "Sherif", today).splitlines() == [
        "- coming · Sunday, December 20 (in 2 days): Wife Dina's birthday on the 20th; no idea yet what to get her",
        "    Sherif spoke of it on 1 day (Dec 13) · you on 4 days, last Dec 17",
    ]
    wife = Fact(id=2, fact="Wife is Dina", said_on="2026-12-10", last_spoken_of="2026-12-17", person_days=2,
                hiro_first="2026-12-13", hiro_last="2026-12-17", hiro_days=2)
    assert fact_line(wife, "Sherif", today) == (
        "- Wife is Dina (Sherif: 2 days, last Dec 17 · you: 2 days, last Dec 17)")
    # never spoken of on a day counted (a thing kept before days were counted, with no day): no line
    assert item_line(Item(id=3, kind="going_on", what="Work", matters_until="2026-12-30"), "Sherif",
                     today) == "- going on: Work"


# -- a whole turn ------------------------------------------------------------------------------------------------------


class _Heard(ScriptedChatModel):
    """A scripted model that keeps what each call was sent."""

    heard: list[str] = []

    async def _agenerate(self, messages: Any, *args: Any, **kwargs: Any) -> Any:
        self.heard.append("\n".join(str(m.content) for m in messages))
        return await super()._agenerate(messages, *args, **kwargs)


@pytest.mark.asyncio
async def test_in_a_whole_turn_the_model_reads_the_persons_memories_and_the_history_stays_clean(
        house: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chat_history, "utc_now", lambda: NOW)  # the clock the conversation in use is told by
    _a_skill(house)
    user_id, conversation_id = await asyncio.to_thread(_michel_known, house)
    await asyncio.to_thread(_using, house, conversation_id, "about_you")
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
    assert "| Married to Sara |" in model.heard[0] and "| Blood test results | coming |" in model.heard[0]
    assert "## Last User Message\n\nhello\n\n## Knowledge retrieved" in model.heard[0]
    # what a turn is shown never enters the kept history
    assert not any("Married to Sara" in str(m.content) for m in final["messages"])
