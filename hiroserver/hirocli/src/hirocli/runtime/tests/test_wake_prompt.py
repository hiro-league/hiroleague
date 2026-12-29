"""The wake's own prompt (Hiro Row 1 - Mind B, phase 12): its sections, pure.

- The system message is the character's text, then "## Reaching out" when the character has such a text.
- The instruction is the owner's setting with the person's name and the answer's form filled in; the form is built
  from the decision's model, its seven fields in order.
- About and Recent events are tables, with who spoke of each thing; a voice that never did reads "not yet".
- The status says now, the last message, the house's limits with today's counts (a limit that is off is left out),
  and the conversations Hiro started lately.
- The history is a transcript: each message with its day and time and who wrote it.
- The sections come in one order, from what changes least to what every wake changes: the instruction, Skills, About,
  Recent events, the history, then the status; the parts Claude keeps end after the instruction, About and the history.
- The reply still says "In a reply, {name} leads." in its own block, word for word as before.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

from hiro_commons.timestamps import dated_datetime

from hirocli.domain.expression import ACTION_WHEN_WORDS, ACTION_WORDS, FEELING_WORDS, STRIP_WORDS
from hirocli.domain.person_memory import CHARACTER, OUTCOME_NOT_KNOWN, PERSON, Fact, Item, spoken_days
from hirocli.domain.said import SAID_KEY, STARTED
from hirocli.runtime.agent_graph import chat_history
from hirocli.runtime.agent_graph.context_assembly import ContextAssembler, SkillRow
from hirocli.runtime.agent_graph.nodes.initiation import decision_form
from hirocli.runtime.agent_graph.wake_prompt import (
    HouseLimits,
    LastMessage,
    Start,
    about_section,
    block,
    history_section,
    instruction,
    kept_ends,
    recent_events_section,
    skills_section,
    status_section,
    wake_system,
)
from hirocli.services.skills.facts import Heading

TODAY = date(2026, 12, 18)
NOW = datetime(2026, 12, 18, 15, 0, tzinfo=UTC)


def test_the_system_message_is_the_characters_text_then_how_it_reaches_out() -> None:
    assert wake_system("You are Hiro.", "Write first like a friend.") == (
        "You are Hiro.\n\n## Reaching out\nWrite first like a friend.")
    assert wake_system("You are Hiro.", "  ") == "You are Hiro."


def test_the_instruction_fills_the_name_and_the_answers_form() -> None:
    form = decision_form(False)
    text = instruction("## Answer\n\nWrite to {name}.\n\n{answer_form}", "Sherif", form)
    assert text.startswith("## Answer\n\nWrite to Sherif.\n\n{\n")
    assert "Whether to write to Sherif now" in text and "{name}" not in text
    # An owner's text with no place for the form still gets it, at its end: without it the answer can't be read
    assert instruction("Write to {name}.", "", form).startswith("Write to the person.\n\n{\n")


def test_the_instruction_holds_hiros_manners_in_their_place_or_before_the_form_it_lacks() -> None:
    manners = "## Manners\n\n- A worry of {name}'s comes first.\n"
    assert instruction("Pick well.\n\n{manners}\n\n## Answer\n\n{answer_form}", "Sherif", "{}", manners=manners) == (
        "Pick well.\n\n## Manners\n\n- A worry of Sherif's comes first.\n\n## Answer\n\n{}")
    assert instruction("Pick well.", "Sherif", "{}", manners=manners) == (
        "Pick well.\n\n## Manners\n\n- A worry of Sherif's comes first.\n\n{}")


def test_the_answers_form_is_the_eight_fields_with_their_types_and_descriptions() -> None:
    # The character's feelings off: the wake's own form, with no feeling in it or in speak's line
    assert decision_form(False).splitlines() == [
        "{",
        '  "speak":          "boolean: Whether to write to {name} now. True: fill message, intent, asks, skill, why_now and '
        'worth_hours. False: fill silence_reason only",',
        '  "message":        "string: The one message, as you would text it",',
        '  "intent":         "string: Where you are going with it, in a few words (\\"how the exam went\\", \\"just '
        'saying hi\\"); you read it again when {name} answers",',
        '  "asks":           "string: What the message asks {name}, in a few words (\\"what they are reading\\"). '
        'Empty when it asks nothing",',
        '  "skill":          "string: The name of the skill the message comes from, as \\"Skills\\" lists it; empty '
        'when it comes from no skill",',
        '  "why_now":        "string: Why this moment, in a few words",',
        '  "worth_hours":    "number: For how many hours it is still worth sending if it has to wait: a few for a '
        '\\"good morning\\", a day or two for asking how an exam went",',
        '  "silence_reason": "string: Why you stay quiet, in a few words"',
        "}",
    ]


def test_with_the_characters_feelings_on_the_form_asks_the_feeling_its_strength_the_strips_sign_and_the_action() -> None:
    lines = decision_form(True).splitlines()
    assert lines[1] == (
        '  "speak":          "boolean: Whether to write to {name} now. True: fill message, feeling, strength, strip, '
        'action, action_when, intent, asks, skill, why_now and worth_hours. False: fill silence_reason only",')
    assert [line.split(":")[0].strip() for line in lines[1:-1]] == [
        '"speak"', '"message"', '"feeling"', '"strength"', '"strip"', '"action"', '"action_when"', '"intent"',
        '"asks"', '"skill"', '"why_now"', '"worth_hours"', '"silence_reason"']
    # The feeling's line is the standard's own words (its names and meanings: domain/tests/test_expression.py)
    assert lines[3] == f'  "feeling":        {json.dumps("string: " + FEELING_WORDS)},'
    assert lines[4] == '  "strength":       "number: How strongly you feel it, from 0 (barely) to 1 (fully)",'
    assert lines[5] == f'  "strip":          {json.dumps("string: " + STRIP_WORDS)},'
    assert lines[6] == f'  "action":         {json.dumps("string: " + ACTION_WORDS)},'
    assert lines[7] == f'  "action_when":    {json.dumps("string: " + ACTION_WHEN_WORDS)},'


def test_about_is_one_table_per_group_with_who_spoke_of_each_fact() -> None:
    wife = Fact(id=1, fact="Wife is Dina", said_on="2026-12-10", last_spoken_of="2026-12-17", person_days=2,
                hiro_first="2026-12-13", hiro_last="2026-12-13", hiro_days=1)
    son = Fact(id=2, fact="Son | Youssef, 13")
    text = about_section("Sherif", [Heading(name="Family", facts=[wife, son])], TODAY)
    assert text == (
        "## About Sherif\n\n"
        "What you know about Sherif, from what Sherif told you, grouped by subject. Use it the way a friend would, "
        "without listing it back.\n\n"
        "### Family\n\n"
        "| Fact | Sherif spoke of it | You spoke of it |\n|---|---|---|\n"
        "| Wife is Dina | 2 days, last Dec 17 | 1 day (Dec 13) |\n"
        "| Son \\| Youssef, 13 | not yet | not yet |"
    )
    assert about_section("Sherif", [], TODAY) is None


def test_about_says_how_many_more_a_long_heading_holds_and_what_reads_them() -> None:
    wife = Fact(id=1, fact="Wife is Dina")

    def ends(more: int, **kw: bool) -> str:
        return (about_section("Sherif", [Heading(name="Family", facts=[wife], more=more)], TODAY, **kw) or "")[-90:]

    assert ends(3, looks_up=True).endswith(
        "| not yet |\n\n3 more under this heading aren't shown, and `look_up` reads them.")
    assert ends(1, looks_up=True).endswith("\n\n1 more under this heading isn't shown, and `look_up` reads it.")
    assert ends(3).endswith("\n\n3 more under this heading aren't shown.")  # the owner switched the look up off
    # A heading none of whose facts is among those shown still says what it holds
    assert (about_section("Sherif", [Heading(name="Work", more=2)], TODAY) or "").endswith(
        "### Work\n\n2 more under this heading aren't shown.")


def test_recent_events_are_a_table_in_the_order_handed_in() -> None:
    gift = Item(id=1, kind="coming", what="Dina's birthday; no gift yet", own_date="2026-12-20",
                said_on="2026-12-13", last_spoken_of="2026-12-13", person_days=1, hiro_first="2026-12-13",
                hiro_last="2026-12-17", hiro_days=4)
    tired = Item(id=2, kind="going_on", what="Sleeps badly")
    assert recent_events_section("Sherif", [gift, tired], TODAY) == (
        "## Recent events\n\n"
        "What Sherif has going on these days: things that fade once they are over (an exam, a trip, a worry). The "
        "last spoken of comes first.\n\n"
        "| Event | Kind | Its day | Note | Sherif spoke of it | You spoke of it |\n|---|---|---|---|---|---|\n"
        "| Dina's birthday; no gift yet | coming | Sunday, December 20 (in 2 days) |  | 1 day (Dec 13) | 4 days, last "
        "Dec 17 |\n"
        "| Sleeps badly | going on |  |  | not yet | not yet |"
    )
    assert recent_events_section("Sherif", [], TODAY) is None


def test_an_events_note_says_that_it_weighs_heavily_and_that_its_outcome_isnt_known() -> None:
    """The marks a reply's line had, as a column (Mind B, phase 16): one, the other, both joined by a comma, or an
    empty cell. A wake's table and a reply's are the same one."""
    results = Item(id=1, kind="coming", what="Blood test results", weight="major", own_date="2026-12-20")
    dinner = Item(id=2, kind="coming", what="Dinner at Sara's parents", own_date="2026-12-17",
                  state=OUTCOME_NOT_KNOWN)
    surgery = Item(id=3, kind="coming", what="His father's surgery", weight="major", own_date="2026-12-17",
                   state=OUTCOME_NOT_KNOWN)
    cold = Item(id=4, kind="going_on", what="A cold", weight="minor")
    section = recent_events_section("Sherif", [results, dinner, surgery, cold], TODAY)
    assert section is not None
    rows = [line.split(" | ") for line in section.splitlines() if line.startswith("| ") and "Event" not in line]
    assert [(row[0].removeprefix("| "), row[3]) for row in rows] == [
        ("Blood test results", "weighs heavily"), ("Dinner at Sara's parents", "outcome not known"),
        ("His father's surgery", "weighs heavily, outcome not known"), ("A cold", "")]


def test_the_skills_have_the_wakes_own_opening_over_the_shared_table() -> None:
    row = SkillRow(name="About you", when="you want to know the person better", status="Nothing asked is waiting.",
                   last_used="Dec 4, in a conversation you started")
    assert skills_section("Sherif", [row]) == (
        "## Skills\n\n"
        "This is a list of skills to help you initiate a conversation. Read the one skill you will use with "
        "`skill_read`, once, before you write a message: its text then stays with you.\n\n"
        "| Skill | When it applies | Status | Last used |\n|---|---|---|---|\n"
        "| About you | you want to know the person better | Nothing asked is waiting. | Dec 4, in a conversation you "
        "started |"
    )
    assert skills_section("Sherif", []) is None


def test_the_sections_come_in_one_order_with_the_status_last() -> None:
    sources = ("about", "history", "skills", "instruction", "status", "recent_events")
    blocks = [block(source, "x") for source in sources]
    assert [b.source for b in sorted(blocks, key=lambda b: b.priority)] == [  # type: ignore[union-attr]
        "instruction", "skills", "about", "recent_events", "history", "status"]
    assert block("about", None) is None and block("about", "") is None


def test_claude_keeps_the_message_up_to_the_instruction_the_person_and_the_history() -> None:
    assemble = ContextAssembler().assemble

    def kept(*sources: str) -> list[str]:
        blocks = [b for b in (block(source, source.upper()) for source in sources) if b is not None]
        message = assemble(blocks=blocks)
        return [message[:end] for end in kept_ends(blocks, assemble)]

    whole = "INSTRUCTION\n\nSKILLS\n\nABOUT\n\nRECENT_EVENTS\n\nHISTORY"
    assert kept("status", "about", "history", "skills", "instruction", "recent_events") == [
        "INSTRUCTION", "INSTRUCTION\n\nSKILLS\n\nABOUT", whole]
    # A section with nothing to show moves its mark to what is shown, and two marks never share a place
    assert kept("instruction", "skills", "status") == ["INSTRUCTION", "INSTRUCTION\n\nSKILLS"]
    assert kept("instruction", "status") == ["INSTRUCTION"]


def test_the_status_says_now_the_last_message_the_limits_and_the_starts() -> None:
    sent = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
    text = status_section(
        "Sherif", now=NOW, last=LastMessage(by_person=True, at=sent),
        limits=HouseLimits(gap_hours=3, most_per_day=2, most_unanswered=1, started_today=1, unanswered_today=0),
        starts=[Start(sent, "How did the exam go?", "the exam", answered=True, skill="About you")])
    assert text.startswith("## Conversation status\n\nWhere the conversation with Sherif stands now.\n\n- **Now:** ")
    assert f"- **Last message:** written by Sherif, on {dated_datetime(sent)} (6 hours ago)" in text
    assert ("- **The house's limits on the conversations you start:** 3 hours or more between two of them; 2 a day at "
            "most (1 so far today); 1 left unanswered in a day at most (0 so far today)") in text
    assert text.endswith(
        "Conversations you started lately:\n\n"
        "| When | Message | Where you were going | Skill | Answered |\n|---|---|---|---|---|\n"
        f"| {dated_datetime(sent)} | How did the exam go? | the exam | About you | yes |")
    # A limit that is off says nothing; with none on, no line; no start, no table; no message, no line
    bare = status_section("Sherif", now=NOW, last=None, limits=HouseLimits(gap_hours=1), starts=[])
    assert "1 hour or more between two of them\n" not in bare and bare.endswith("1 hour or more between two of them")
    assert "Last message" not in bare and "Conversations you started" not in bare
    assert "limits" not in status_section("Sherif", now=NOW, last=None, limits=HouseLimits(), starts=[])


def test_the_history_is_a_transcript_with_times_and_who_wrote_each_message() -> None:
    rows = [
        {"external_id": "s1", "sender_type": "agent", "body": "How was the dinner?", "created_at": "2026-12-17T18:00:00Z",
         "metadata": {SAID_KEY: {"kind": STARTED.name, "stamp": {"intent": "the dinner"}}}},
        {"external_id": "u1", "sender_type": "user", "body": "Lovely", "created_at": "2026-12-17T18:30:00Z",
         "metadata": {"pictures": ["a cake"]}},
        {"external_id": "a1", "sender_type": "agent", "body": "Glad!", "created_at": "2026-12-17T18:31:00Z",
         "metadata": {"in_reply_to": "u1"}},
    ]
    lines = chat_history.transcript(rows, "Sherif")
    at = [dated_datetime(datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))) for r in rows]
    assert lines == [
        f"- {at[0]} · you: [I started this — to: the dinner] How was the dinner?",
        f"- {at[1]} · Sherif: Lovely\n  [A picture: a cake]",
        f"- {at[2]} · you: Glad!",
    ]
    assert history_section("Sherif", lines).startswith(  # type: ignore[union-attr]
        "## Conversation history\n\nThe last messages between Sherif and you, oldest first, each with its day and "
        "time. Read them to see how the conversation ended.\n\n- ")
    assert history_section("Sherif", []) is None


def test_each_voices_days_read_as_a_cell() -> None:
    fact = Fact(id=1, fact="x", said_on="2026-12-10", last_spoken_of="2026-12-17", person_days=2,
                hiro_first="2026-12-13", hiro_last="2026-12-13", hiro_days=1)
    assert spoken_days(fact, PERSON, TODAY) == "2 days, last Dec 17"
    assert spoken_days(fact, CHARACTER, TODAY) == "1 day (Dec 13)"
    assert spoken_days(Fact(id=2, fact="y"), PERSON, TODAY) == ""
