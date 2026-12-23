"""A skill's status line (the harness plan, phase 1), the same code for every skill: what is known, the questions that
wait (the latest first; a reply lists a few and counts the rest), every refusal, and how its last use ended."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from hirocli.domain.person_memory import Fact, Group
from hirocli.domain.skill_records import Entry
from hirocli.domain.skill_uses import INTERRUPTED, LEFT, LOST_INTEREST, OFF, QUIET, SkillUse
from hirocli.services.skills.loaded import last_used_words
from hirocli.services.skills.status import Standing, status_line

TODAY = date(2026, 12, 12)
NOON = datetime(2026, 12, 3, 12, 0).astimezone()


def _entry(n: int, what: str, ended: str = "", at: datetime = NOON) -> Entry:
    return Entry(id=n, user_id=1, character_id="hiro", skill="about_you", what=what,
                 started_at=at.astimezone(UTC).isoformat(), ended=ended, ended_at="x" if ended else "")


def _use(began: datetime, *, by_hiro: bool = False, ended: datetime | None = None, how: str = "", why: str = "",
         stands: str = "") -> SkillUse:
    return SkillUse(id=1, user_id=1, character_id="hiro", skill="about_you", channel_id=1, read_at="m-1",
                    by_hiro=by_hiro, began=began.astimezone(UTC).isoformat(), stands=stands, how=how, why=why,
                    ended=ended.astimezone(UTC).isoformat() if ended else "")


def _group(name: str, *facts: str) -> Group:
    return Group(id=1, name=name, facts=[Fact(id=i, fact=f) for i, f in enumerate(facts, 1)])


def test_it_says_what_is_known_what_waits_the_latest_first_and_what_was_refused() -> None:
    assert status_line(Standing(), TODAY) == "You know nothing about them for this skill yet."
    known = [_group("Work", "builds software", "works from home"), _group("Family", "two kids"), _group("Empty")]
    assert status_line(Standing(about=known), TODAY) == "You know 3 things about them (Work, Family)."
    record = [_entry(1, "his age"), _entry(2, "his work", "answered"), _entry(3, "what he earns", "refused"),
              _entry(4, "his weekends", at=NOON + timedelta(days=2))]
    assert status_line(Standing(record=record, about=[_group("Work", "builds software")]), TODAY) == (
        "You know 1 thing about them (Work). Asked, no answer yet: his weekends (Dec 5); his age (Dec 3). "
        "Asked and refused, never ask again: what he earns.")  # an answered one isn't listed: it is a fact


def test_a_reply_lists_the_latest_waiting_questions_and_counts_the_older_a_wake_lists_them_all() -> None:
    record = [_entry(n, f"q{n}") for n in range(1, 9)] + [_entry(n, f"no{n}", "refused") for n in range(9, 18)]
    reply = status_line(Standing(record=record), TODAY, waiting_shown=5)
    assert "Asked, no answer yet: q8 (Dec 3); q7 (Dec 3); q6 (Dec 3); q5 (Dec 3); q4 (Dec 3); and 3 older." in reply
    assert all(f"no{n}" in reply for n in range(9, 18))  # a refusal is never left out
    wake = status_line(Standing(record=record), TODAY)
    assert all(f"q{n} (" in wake for n in range(1, 9)) and "older" not in wake


def test_it_ends_with_how_the_last_use_ended_and_where_it_stopped() -> None:
    left = _use(NOON, ended=NOON, how=LEFT, why=LOST_INTEREST, stands="Asked about his work, his weekends are left")
    assert status_line(Standing(ended=left), TODAY).endswith(
        " Left Dec 3: they lost interest. Where it stopped: Asked about his work, his weekends are left")
    cut = _use(NOON, ended=NOON, how=LEFT, why=INTERRUPTED, stands="His weekends are left")
    assert status_line(Standing(ended=cut), TODAY).endswith(
        " Left Dec 3: it was interrupted before it was finished. Where it stopped: His weekends are left")
    quiet = _use(NOON, ended=NOON, how=QUIET)
    assert status_line(Standing(ended=quiet), TODAY).endswith(" The conversation went quiet Dec 3.")
    # Ended by the owner's switch: only where it stopped is said, once the skill is on again
    off = _use(NOON, ended=NOON, how=OFF, stands="Asked about his work")
    assert status_line(Standing(ended=off), TODAY).endswith(" yet. Where it stopped: Asked about his work")
    assert status_line(Standing(ended=_use(NOON, ended=NOON, how=OFF)), TODAY).endswith(" yet.")


def test_a_question_whose_time_cant_be_read_is_listed_without_its_day() -> None:
    broken = Entry(id=1, user_id=1, character_id="hiro", skill="about_you", what="his age", started_at="", ended="",
                   ended_at="")
    assert "Asked, no answer yet: his age." in status_line(Standing(record=[broken]), TODAY)


def test_the_last_use_reads_as_a_day_and_where() -> None:
    assert last_used_words(_use(NOON), TODAY) == "Dec 3, in a reply"
    assert last_used_words(_use(NOON, by_hiro=True), TODAY) == "Dec 3, in a conversation you started"
    assert last_used_words(_use(NOON - timedelta(days=365)), TODAY) == "Dec 3, 2025, in a reply"
    assert last_used_words(None, TODAY) == "not yet"
