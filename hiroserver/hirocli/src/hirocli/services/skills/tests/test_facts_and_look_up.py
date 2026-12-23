"""Which facts a turn shows and what a look up answers, the pure rules (the harness plan, phase 3; whole turns:
``runtime/tests/test_facts_when_needed.py``)."""

from __future__ import annotations

from hirocli.domain.person_memory import Fact, Group
from hirocli.services.skills import look_up
from hirocli.services.skills.facts import headings
from hirocli.services.skills.look_up import Said, answer, asked_for
from hirocli.services.skills.registry import Skill

ABOUT = Skill(id="about_you", name="About you", when="", text="")
MEDIA = Skill(id="media", name="Media", when="", text="")
_IDS = iter(range(1, 10_000))


def _group(skill: str, name: str, *facts: str | tuple[str, str]) -> Group:
    """A group whose facts are words, or words with the day the person last spoke of them."""
    pairs = [(f, "") if isinstance(f, str) else f for f in facts]
    return Group(id=next(_IDS), name=name, skill=skill,
                 facts=[Fact(id=next(_IDS), fact=f, last_spoken_of=day) for f, day in pairs])


KNOWN = [_group("about_you", "Family", "Married to Sara", "Two kids"), _group("media", "Films", "Loves Arrival"),
         _group("about_you", "Films", "Once acted in one"), _group("about_you", "Empty"),
         _group("gone", "Trips", "Went to Rome")]


# -- the headings a turn shows ------------------------------------------------------------------------------------------


def test_only_the_headings_of_the_skills_hiro_has_or_uses_are_read_an_empty_one_never() -> None:
    assert [h.full for h in headings(KNOWN, [ABOUT, MEDIA])] == ["About you: Family", "Media: Films", "About you: Films"]
    assert [h.name for h in headings(KNOWN, [ABOUT, MEDIA], of={"media"})] == ["Films"]
    assert headings(KNOWN, [ABOUT, MEDIA], of=set()) == [] and headings(KNOWN, []) == []


def test_two_headings_of_one_name_are_each_called_by_their_skill() -> None:
    assert [h.name for h in headings(KNOWN, [ABOUT, MEDIA])] == ["Family", "Media: Films", "About you: Films"]


def test_past_its_size_a_skill_shows_the_facts_last_spoken_of_and_counts_the_rest() -> None:
    long = [_group("about_you", "Family", ("old", "2026-01-01"), ("newest", "2026-12-01")),
            _group("about_you", "Work", ("older", "2025-01-01"), ("no day", "")),
            _group("media", "Films", ("very old", "2020-01-01"))]
    shown = headings(long, [ABOUT, MEDIA], most=2)
    # Each skill has its own size: the two About you facts last spoken of, and Media's one
    assert [(h.name, [f.fact for f in h.facts], h.more) for h in shown] == [
        ("Family", ["old", "newest"], 0), ("Work", [], 2), ("Films", ["very old"], 0)]
    assert [h.more for h in headings(long, [ABOUT, MEDIA])] == [0, 0, 0]


# -- what a look up answers ---------------------------------------------------------------------------------------------

ALL = headings(KNOWN, [ABOUT, MEDIA])
EARLIER = [Said("Sun, Dec 6, 9:05 AM", "Michel", "The venue is\nin Zamalek"), Said("Sun, Dec 6, 9:06 AM", "you", "Lovely!")]
SPOKEN = "This conversation:\n[Sun, Dec 6, 9:05 AM] Michel: The venue is in Zamalek"


def test_each_heading_asked_for_is_given_in_full_once_in_the_order_asked() -> None:
    assert answer(["Media: Films", "about you:  family", "About you: Family"], "", ALL, []) == (
        "Media: Films:\n- Loves Arrival\n\nFamily:\n- Married to Sara\n- Two kids")


def test_a_name_with_no_skill_gives_every_heading_of_that_name() -> None:
    assert answer(["films"], "", ALL, []) == "Media: Films:\n- Loves Arrival\n\nAbout you: Films:\n- Once acted in one"


def test_a_name_that_isnt_there_is_answered_with_those_there_are() -> None:
    there = "The headings: About you: Family; Media: Films; About you: Films."
    assert answer(["About you: Trips"], "", ALL, []) == f'There is no heading named "About you: Trips". {there}'
    assert answer([], "", ALL, []) == f'There is no heading named "". {there}'
    assert answer(["Family", "Work"], "", [], []) == "You know nothing about them yet."


def test_the_earlier_part_is_its_messages_each_with_who_wrote_it_and_when() -> None:
    assert answer(["this conversation"], "", ALL, EARLIER) == f"{SPOKEN}\n[Sun, Dec 6, 9:06 AM] you: Lovely!"
    assert answer(["This conversation"], "", [], []) == "All of this conversation is in front of you."


def test_words_keep_what_holds_them_all_else_what_holds_any() -> None:
    assert answer(["This conversation"], "ZAMALEK venue", ALL, EARLIER) == SPOKEN
    assert answer(["This conversation"], "wedding venue", ALL, EARLIER) == SPOKEN
    assert answer(["This conversation"], "horses", ALL, EARLIER) == (
        'Nothing in the earlier part of this conversation holds "horses".')
    assert answer(["Family"], "kids", ALL, []) == "Family:\n- Two kids"
    assert answer(["Media: Films"], "horror", ALL, []) == 'Nothing under "Media: Films" holds "horror".'


def test_an_answer_past_its_set_length_says_there_is_more() -> None:
    many = [Said("Sun", "you", f"{n} " + "x" * 5_000) for n in range(40)]
    said = answer(["This conversation", "Family"], "", ALL, many)
    assert len(said) < look_up._ANSWER_CHARS + 500 and said.count("(There is more: the rest isn't shown.)") == 1
    assert "[Sun] you: 0 x" in said and "…" in said and "39 x" not in said


def test_a_later_turn_reads_what_was_asked_for() -> None:
    assert asked_for(["About you: Family", "This conversation"], "") == "About you: Family, This conversation"
    assert asked_for(["This conversation"], " the\nvenue ") == "This conversation (words: the venue)"
    assert asked_for([], "") == "nothing" and len(asked_for(["x" * 900], "")) == look_up._LATER_CHARS + 1
