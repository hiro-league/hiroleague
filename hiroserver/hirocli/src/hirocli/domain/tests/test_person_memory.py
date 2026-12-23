"""The two memories Hiro keeps of a person (Hiro Row 1 - Mind B): About you and short-term memory.

- An item's life is settled by its dates: live, outcome not known once its own date passed, expired once the day it
  stops mattering passed, closed when the person says so. A new date makes it live again.
- Each edit memory extraction returns is applied, or left out with its reason while the others are applied.
- A changed item is the same item, and the day it was last spoken of is set by code.
- An item that is over (closed, expired, or left past the size limit) is never read back for a turn: it is kept, with
  its state and the day it ended, for the owner to see, and the sweep removes it once it has been over for
  the owner's days (``KEPT``). A change memory extraction gives it puts it back on the person's mind; it can't be
  closed again, and a word about it with nothing new counts no day.
- A person's short-term memory is held to its size: the longest not spoken of leave first, the lightest among equals.
- A person's memories are their own: another person, or another character, reads none of them.
- The owner corrects them: a fact's words and group, a group's name or its merge, an item's fields, a removal. A
  correction never moves the day the person said or last spoke of it, and one that can't be kept is refused in words.
- Every remembered thing keeps both voices: for the person and the character, the first day, the last and on how
  many days each spoke of it. Days are counted, not messages. Something that happened stays by its weight.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from hiro_commons.sqlite import opened

from hirocli.domain import data_store
from hirocli.domain import person_memory as pm
from hirocli.domain.data_store import data_db_path, ensure_data_db, get_default_user_id
from hirocli.domain.memory_ingest_cursor import get_read_to
from hirocli.domain import skill_records
from hirocli.domain.person_memory import AskEdit, Edits, Fact, FactEdit, Item, ItemEdit, SpokeOf

TODAY = "2026-12-06"
KEPT = 30  # the days an item that is over is kept to be seen
HIRO = "hiro"


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    return tmp_path


def _apply(ws: Path, edits: Edits, *, day: str = TODAY, today: str = TODAY, size: int = 30, most_new: int = 5,
           user: int | None = None, character: str = HIRO, **kw) -> list[dict[str, str]]:
    return pm.apply(ws, user or get_default_user_id(ws), character, edits, day=day, today=today, size=size,
                    most_new=most_new, **kw)


def _item(what: str = "blood test results", **kw) -> ItemEdit:
    return ItemEdit(**{"kind": "coming", "what": what, "matters_until": "2026-12-12", **kw})


def _items(ws: Path, today: str = TODAY) -> list[Item]:
    return pm.items(ws, get_default_user_id(ws), HIRO, today)


def _kinds(done: list[dict[str, str]]) -> list[str]:
    return [d["kind"] for d in done]


# -- an item's life ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("closed", "own", "until", "today", "state"), [
    (False, "", "2026-12-12", "2026-12-06", pm.LIVE),
    (False, "2026-12-08", "2026-12-12", "2026-12-08", pm.LIVE),  # its own day itself: still coming
    (False, "2026-12-08", "2026-12-12", "2026-12-09", pm.OUTCOME_NOT_KNOWN),
    (False, "2026-12-08", "2026-12-12", "2026-12-12", pm.OUTCOME_NOT_KNOWN),  # the last day it matters
    (False, "2026-12-08", "2026-12-12", "2026-12-13", pm.EXPIRED),
    (False, "", "2026-12-12", "2026-12-13", pm.EXPIRED),
    (True, "2026-12-08", "2026-12-12", "2026-12-06", pm.CLOSED),
    (True, "", "2026-12-12", "2026-12-20", pm.CLOSED),
])
def test_an_items_state_follows_its_dates(closed: bool, own: str, until: str, today: str, state: str) -> None:
    assert pm.state_of(kind="coming", closed=closed, own_date=own, matters_until=until, today=today) == state


@pytest.mark.parametrize("kind", ["happened", "going_on"])
def test_only_an_event_that_was_coming_has_an_outcome_to_hear(kind: str) -> None:
    """A fix: a dinner the person told of as happened read "outcome not known" the day after, and Hiro asked how it
    went. It stays live until it fades."""
    def on(today: str) -> str:
        return pm.state_of(kind=kind, closed=False, own_date="2026-12-08", matters_until="2026-12-12", today=today)

    assert [on("2026-12-08"), on("2026-12-09"), on("2026-12-12")] == [pm.LIVE] * 3
    assert on("2026-12-13") == pm.EXPIRED


def test_an_item_that_left_stays_left_and_a_closed_one_stays_closed() -> None:
    def state(until: str, *, closed: bool) -> str:
        return pm.state_of(kind="coming", closed=closed, left=True, own_date="", matters_until=until, today=TODAY)

    assert state("2026-12-12", closed=False) == pm.LEFT
    assert state("2026-12-01", closed=False) == pm.LEFT
    assert state("2026-12-12", closed=True) == pm.CLOSED


def test_an_item_goes_through_its_life(ws: Path) -> None:
    _apply(ws, Edits(items=[_item(own_date="2026-12-08")]))
    assert [i.state for i in _items(ws, "2026-12-08")] == [pm.LIVE]
    # Its own date passes: the outcome isn't known, and it is still read
    waiting = _items(ws, "2026-12-09")
    assert [i.state for i in waiting] == [pm.OUTCOME_NOT_KNOWN]
    # The person gives it a new date: the same item, live again
    done = _apply(ws, Edits(items=[_item(id=waiting[0].id, own_date="2026-12-11", matters_until="2026-12-14")]),
                  day="2026-12-09", today="2026-12-09")
    assert _kinds(done) == [pm.ITEM_CHANGED]
    again = _items(ws, "2026-12-09")
    assert [(i.id, i.state, i.own_date) for i in again] == [(waiting[0].id, pm.LIVE, "2026-12-11")]
    # The day it stops mattering passes: it is gone from what is read
    assert _items(ws, "2026-12-15") == []


def test_an_item_whose_outcome_isnt_known_closes_when_the_person_tells_how_it_went(ws: Path) -> None:
    _apply(ws, Edits(items=[_item(own_date="2026-12-08")]))
    item = _items(ws, "2026-12-09")[0]
    done = _apply(ws, Edits(closed_items=[item.id], items=[
        ItemEdit(kind="happened", what="the blood test came back fine", matters_until="2026-12-11")]),
        day="2026-12-09", today="2026-12-09")
    assert sorted(_kinds(done)) == [pm.ITEM_ADDED, pm.ITEM_CLOSED]
    assert [i.what for i in _items(ws, "2026-12-09")] == ["the blood test came back fine"]


def test_an_item_the_person_told_the_outcome_of_becomes_what_happened_and_fades_by_its_weight(ws: Path) -> None:
    """How it went is kept on the item itself: Hiro can still speak of it, until code lets it go."""
    _apply(ws, Edits(items=[_item("the chemistry exam", own_date="2026-12-08", weight="major")]))
    exam = _items(ws, "2026-12-09")[0]
    assert exam.state == pm.OUTCOME_NOT_KNOWN
    done = _apply(ws, Edits(items=[ItemEdit(id=exam.id, kind="happened", what="the chemistry exam went well",
                                            weight="major", own_date="2026-12-08")]),
                  day="2026-12-09", today="2026-12-09")
    assert _kinds(done) == [pm.ITEM_CHANGED]
    [kept] = _items(ws, "2026-12-09")
    assert (kept.id, kept.kind, kept.what, kept.state) == (exam.id, "happened", "the chemistry exam went well", pm.LIVE)
    assert kept.matters_until == pm.happened_until("2026-12-09", "major")
    after = (date.fromisoformat(kept.matters_until) + timedelta(days=1)).isoformat()
    assert _items(ws, kept.matters_until) and _items(ws, after) == []


def test_a_changed_item_is_the_same_item_and_code_sets_when_it_was_last_spoken_of(ws: Path) -> None:
    _apply(ws, Edits(items=[_item("job interview on Tuesday", own_date="2026-12-08", weight="normal")]),
           day="2026-12-04", today="2026-12-04")
    first = _items(ws)[0]
    assert (first.said_on, first.last_spoken_of) == ("2026-12-04", "2026-12-04")
    done = _apply(ws, Edits(items=[_item("job interview, moved to Thursday", id=first.id, own_date="2026-12-10",
                                         weight="major", matters_until="2026-12-14")]))
    assert done[0]["kind"] == pm.ITEM_CHANGED and "Tuesday" in done[0]["before"]
    changed = _items(ws)
    assert len(changed) == 1 and changed[0].id == first.id
    assert (changed[0].own_date, changed[0].weight, changed[0].matters_until) == ("2026-12-10", "major", "2026-12-14")
    assert (changed[0].said_on, changed[0].last_spoken_of) == ("2026-12-04", TODAY)


def _over(ws: Path, today: str = TODAY) -> list[tuple[str, str, str]]:
    return [(i.what, i.state, i.ended_on) for i in pm.over(ws, get_default_user_id(ws), HIRO, today)]


def test_a_closed_or_expired_item_is_never_read_back_but_kept_to_be_seen_until_the_sweep(ws: Path) -> None:
    _apply(ws, Edits(items=[_item("dinner at Sara's parents", matters_until="2026-12-07"),
                            _item("the car's service"), _item("the school play", matters_until="2027-02-01")]))
    car = next(i for i in _items(ws) if i.what == "the car's service")
    assert _kinds(_apply(ws, Edits(closed_items=[car.id]))) == [pm.ITEM_CLOSED]
    assert [i.what for i in _items(ws, "2026-12-08")] == ["the school play"]  # one closed, one past its day
    # Kept apart, the last ended first: the day it was closed, the last day the other mattered
    assert _over(ws, "2026-12-08") == [("dinner at Sara's parents", pm.EXPIRED, "2026-12-07"),
                                       ("the car's service", pm.CLOSED, TODAY)]
    assert pm.sweep(ws, "2026-12-08", KEPT) == 0  # over for a day or two: still kept
    # Once over for longer than they are kept, the sweep removes them; the live one stays
    day_after = (date.fromisoformat("2026-12-07") + timedelta(days=KEPT + 1)).isoformat()
    assert pm.sweep(ws, day_after, KEPT) == 2
    with opened(data_db_path(ws)) as conn:
        assert [r[0] for r in conn.execute("SELECT what FROM short_term_items")] == ["the school play"]
    assert pm.sweep(ws, day_after, KEPT) == 0
    # The owner keeps them longer: the same day, nothing goes
    _apply(ws, Edits(items=[_item("the dentist", matters_until="2026-12-07")]))
    assert pm.sweep(ws, day_after, KEPT + 10) == 0


def test_an_item_closed_before_its_day_was_kept_ends_on_its_last_change(ws: Path) -> None:
    _apply(ws, Edits(items=[_item("the car's service")]))
    with opened(data_db_path(ws)) as conn:
        conn.execute("UPDATE short_term_items SET closed = 1, closed_on = '', updated_at = '2026-11-01T09:00:00Z'")
    assert _over(ws) == [("the car's service", pm.CLOSED, "2026-11-01")]
    assert pm.sweep(ws, "2026-12-02", KEPT) == 1  # over since Nov 1: past the days it is kept


@pytest.mark.parametrize("state", [pm.CLOSED, pm.EXPIRED, pm.LEFT])
def test_a_change_to_an_item_that_is_over_puts_it_back_on_their_mind(ws: Path, state: str) -> None:
    """A fix: a trip the person told about once it was off the list became a second item, dated the day it was told."""
    _apply(ws, Edits(items=[_item("the trip to Luxor", own_date="2026-12-04",
                                  matters_until="2026-12-05" if state == pm.EXPIRED else "2026-12-12")]),
           day="2026-12-01", today="2026-12-01")
    trip = _items(ws, "2026-12-01")[0]
    if state == pm.CLOSED:
        _apply(ws, Edits(closed_items=[trip.id]))
    if state == pm.LEFT:
        _apply(ws, Edits(items=[_item("the exam")]), size=1)
    assert [i.state for i in pm.over(ws, get_default_user_id(ws), HIRO, TODAY)] == [state]
    done = _apply(ws, Edits(items=[ItemEdit(id=trip.id, kind="happened", what="the trip to Luxor went well",
                                            own_date="2026-12-04")]))
    assert _kinds(done) == [pm.ITEM_CHANGED] and "the trip to Luxor" in done[0]["before"]
    [back] = [i for i in _items(ws) if i.id == trip.id]
    assert (back.what, back.state, back.own_date, back.ended_on) == ("the trip to Luxor went well", pm.LIVE,
                                                                     "2026-12-04", "")
    # The same item: the first day it was said stays, today counts, and it fades from today by its weight
    assert (back.said_on, back.last_spoken_of, back.person_days) == ("2026-12-01", TODAY, 2)
    assert back.matters_until == pm.happened_until(TODAY, "normal") and _over(ws) == []


def test_an_item_that_is_over_keeps_the_day_it_ended_whatever_else_is_said_of_it(ws: Path) -> None:
    _apply(ws, Edits(items=[_item("the car's service"), _item("the party", matters_until="2026-12-07")]))
    car, party = sorted(_items(ws), key=lambda i: i.id)
    _apply(ws, Edits(closed_items=[car.id]))
    later = "2026-12-09"
    was = _over(ws, later)
    done = _apply(ws, Edits(closed_items=[car.id, party.id],
                            items=[_item("the party", id=party.id, matters_until="2026-12-08")],  # still over
                            spoke_of=[SpokeOf(thing="item", id=car.id, who="person")]), day=later, today=later)
    assert _kinds(done) == [pm.NOT_APPLIED] * 4
    assert _over(ws, later) == was == [("the party", pm.EXPIRED, "2026-12-07"), ("the car's service", pm.CLOSED, TODAY)]
    with pytest.raises(pm.NotThere):  # nor is it the owner's to correct or remove as one on their mind
        pm.remove_item(ws, get_default_user_id(ws), HIRO, car.id, later)


def test_an_item_that_is_over_is_changed_only_by_its_own_person(ws: Path) -> None:
    _apply(ws, Edits(items=[_item("the car's service")]))
    car = _items(ws)[0]
    _apply(ws, Edits(closed_items=[car.id]))
    assert _kinds(_apply(ws, Edits(items=[_item("theirs", id=car.id)]), character="another")) == [pm.NOT_APPLIED]
    assert _over(ws) == [("the car's service", pm.CLOSED, TODAY)]


# -- the size --------------------------------------------------------------------------------------------------------


def _held(id_: int, spoken: str, weight: str = "normal") -> Item:
    return Item(id=id_, kind="going_on", what=f"item {id_}", weight=weight, last_spoken_of=spoken,  # type: ignore[arg-type]
                matters_until="2027-01-01")


def test_past_its_size_the_longest_not_spoken_of_leave_first_the_lightest_among_equals() -> None:
    held = [_held(1, "2026-12-01", "major"), _held(2, "2026-12-05"), _held(3, "2026-12-03", "major"),
            _held(4, "2026-12-03", "minor"), _held(5, "2026-12-06", "minor")]
    assert pm.leaving(held, 5) == []
    assert [i.id for i in pm.leaving(held, 4)] == [1]  # the longest not spoken of, whatever it weighs
    assert [i.id for i in pm.leaving(held, 2)] == [1, 4, 3]  # of one day, the lightest first


def test_a_persons_short_term_memory_is_held_to_its_size(ws: Path) -> None:
    _apply(ws, Edits(items=[_item("an old worry")]), day="2026-12-01", today="2026-12-01")
    _apply(ws, Edits(items=[_item("the trip")]), day="2026-12-03", today="2026-12-03")
    done = _apply(ws, Edits(items=[_item("the exam")]), size=2)
    assert _kinds(done) == [pm.ITEM_ADDED, pm.ITEM_LEFT] and done[1]["what"] == "an old worry"
    assert [i.what for i in _items(ws)] == ["the exam", "the trip"]
    # The one that left is kept as left, out of what is read and out of the count
    assert _over(ws) == [("an old worry", pm.LEFT, TODAY)]
    assert _kinds(_apply(ws, Edits(items=[_item("the move")]), size=3)) == [pm.ITEM_ADDED]
    assert len(_items(ws)) == 3


def test_an_item_past_its_day_doesnt_count_toward_the_size(ws: Path) -> None:
    _apply(ws, Edits(items=[_item("last week's party", matters_until="2026-12-02")]),
           day="2026-12-01", today="2026-12-01")
    _apply(ws, Edits(items=[_item("the trip")]), day="2026-12-03", today="2026-12-03")
    done = _apply(ws, Edits(items=[_item("the exam")]), size=2)
    assert _kinds(done) == [pm.ITEM_ADDED]
    assert [i.what for i in _items(ws)] == ["the exam", "the trip"]


def test_one_runs_new_items_are_capped_and_the_heaviest_are_kept(ws: Path) -> None:
    done = _apply(ws, Edits(items=[_item("a haircut", weight="minor"), _item("the operation", weight="major"),
                                   _item("dinner with friends", weight="normal")]), most_new=2)
    assert _kinds(done) == [pm.NOT_APPLIED, pm.ITEM_ADDED, pm.ITEM_ADDED]
    assert "2 new items" in done[0]["why"]
    assert sorted(i.what for i in _items(ws)) == ["dinner with friends", "the operation"]


# -- facts -----------------------------------------------------------------------------------------------------------


def _about(ws: Path, character: str = HIRO) -> dict[str, list[str]]:
    return {g.name: [f.fact for f in g.facts] for g in pm.about(ws, get_default_user_id(ws), character)}


def test_a_fact_is_added_under_a_group_that_fits_or_a_new_one(ws: Path) -> None:
    done = _apply(ws, Edits(facts=[FactEdit(skill="About you", group="Work", fact="his own software projects"),
                                   FactEdit(skill="About you", group="Family", fact="married to Sara"),
                                   FactEdit(skill="About you", group="work", fact="works from home")]))
    assert _kinds(done) == [pm.FACT_ADDED] * 3
    assert _about(ws) == {"Work": ["his own software projects", "works from home"], "Family": ["married to Sara"]}


def test_a_fact_is_changed_in_place_and_a_group_left_empty_goes(ws: Path) -> None:
    _apply(ws, Edits(facts=[FactEdit(skill="About you", group="Home", fact="lives in Cairo")]))
    fact = pm.about(ws, get_default_user_id(ws), HIRO)[0].facts[0]
    done = _apply(ws, Edits(facts=[FactEdit(id=fact.id, skill="About you", group="Places", fact="lives in Alexandria")]))
    assert done[0]["kind"] == pm.FACT_CHANGED and done[0]["before"] == "Home: lives in Cairo"
    assert _about(ws) == {"Places": ["lives in Alexandria"]}
    assert pm.about(ws, get_default_user_id(ws), HIRO)[0].facts[0].id == fact.id


# -- each skill's own facts -------------------------------------------------------------------------------------------


def _filed(named: str, otherwise: str) -> str:
    """The skill a name stands for: Media, About you, one that is switched off ("Garden"), and any other name for
    none."""
    return {"Media": "media", "About you": "about_you", "Garden": ""}.get(named, otherwise)


NAMES = {"media": "Media", "about_you": "About you"}


def _by_skill(ws: Path) -> dict[str, dict[str, list[str]]]:
    found: dict[str, dict[str, list[str]]] = {}
    for g in pm.about(ws, get_default_user_id(ws), HIRO):
        found.setdefault(g.skill, {})[g.name] = [f.fact for f in g.facts]
    return found


def test_a_fact_is_kept_under_the_skill_it_fits_and_a_groups_name_is_used_once_within_a_skill(ws: Path) -> None:
    done = _apply(ws, Edits(facts=[FactEdit(skill="Media", group="Likes", fact="slow, strange shows"),
                                   FactEdit(skill="About you", group="Likes", fact="tea"),
                                   FactEdit(skill="Media", group="likes", fact="Severance"),
                                   FactEdit(skill="nothing there", group="Work", fact="a teacher"),
                                   FactEdit(skill="Garden", group="Balcony", fact="grows basil")]),
                  fact_skill=_filed, names=NAMES)
    assert _by_skill(ws) == {"media": {"Likes": ["slow, strange shows", "Severance"]},
                             "about_you": {"Likes": ["tea"], "Work": ["a teacher"]}}
    # The run's record says where each went; one for a skill that is switched off isn't kept, and says why
    assert [(d["kind"], d["where"]) for d in done] == [
        (pm.FACT_ADDED, "Media / Likes"), (pm.FACT_ADDED, "About you / Likes"), (pm.FACT_ADDED, "Media / likes"),
        (pm.FACT_ADDED, "About you / Work"), (pm.NOT_APPLIED, "Balcony")]
    assert "switched off" in done[-1]["why"]


def test_a_fact_moves_to_another_skill_by_its_id_and_stays_under_its_own_when_none_is_named(ws: Path) -> None:
    _apply(ws, Edits(facts=[FactEdit(skill="About you", group="Films", fact="loved Severance")]), fact_skill=_filed,
           day="2026-12-01")
    fact = pm.about(ws, get_default_user_id(ws), HIRO)[0].facts[0]
    moved = _apply(ws, Edits(facts=[FactEdit(id=fact.id, skill="Media", group="Films", fact="loved Severance")]),
                   fact_skill=_filed, names=NAMES, day="2026-12-04")
    assert (moved[0]["where"], moved[0]["before"]) == ("Media / Films", "About you / Films: loved Severance")
    [group] = pm.about(ws, get_default_user_id(ws), HIRO)  # the group it left went, with nothing left in it
    assert (group.skill, group.facts[0].id, group.facts[0].said_on, group.facts[0].person_days) == (
        "media", fact.id, "2026-12-01", 2)
    # A name that is no skill's moves nothing, and one switched off takes nothing
    _apply(ws, Edits(facts=[FactEdit(id=fact.id, skill="?", group="Films", fact="loved Severance, all of it")]),
           fact_skill=_filed)
    _apply(ws, Edits(facts=[FactEdit(id=fact.id, skill="Garden", group="Films", fact="x")]), fact_skill=_filed)
    assert _by_skill(ws) == {"media": {"Films": ["loved Severance, all of it"]}}


def test_the_owner_moves_a_fact_and_a_group_to_another_skill(ws: Path) -> None:
    _apply(ws, Edits(facts=[FactEdit(skill="About you", group="Films", fact="loved Severance"),
                            FactEdit(skill="About you", group="Films", fact="wants to see Hamnet"),
                            FactEdit(skill="About you", group="Books", fact="is reading Ishiguro"),
                            FactEdit(skill="Media", group="Books", fact="no crime novels")]), fact_skill=_filed)
    user = get_default_user_id(ws)
    ids = {f.fact: f.id for g in pm.about(ws, user, HIRO) for f in g.facts}
    groups = {(g.skill, g.name): g.id for g in pm.about(ws, user, HIRO)}
    # One fact, to a group of its own there; with no skill given, it stays under its own
    pm.correct_fact(ws, user, HIRO, ids["wants to see Hamnet"], fact="wants to see Hamnet", group="To try", skill="media")
    pm.correct_fact(ws, user, HIRO, ids["wants to see Hamnet"], fact="wants to see Hamnet soon", group="To try")
    # A whole group, its name kept; a name taken there is a merge
    pm.rename_group(ws, user, HIRO, groups["about_you", "Films"], "Films", skill="media")
    with pytest.raises(pm.PersonMemoryError, match="merge into it"):
        pm.rename_group(ws, user, HIRO, groups["about_you", "Books"], "Books", skill="media")
    pm.merge_group(ws, user, HIRO, groups["about_you", "Books"], groups["media", "Books"])
    assert _by_skill(ws) == {"media": {"Films": ["loved Severance"], "To try": ["wants to see Hamnet soon"],
                                       "Books": ["is reading Ishiguro", "no crime novels"]}}
    with pytest.raises(pm.NotThere):
        pm.rename_group(ws, user, "another-character", groups["about_you", "Films"], "Films", skill="media")


# The groups' table and its index as they stood before a group had its skill
_GROUPS_BEFORE = """
    CREATE TABLE about_groups (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id      INTEGER NOT NULL REFERENCES users(id),
        character_id TEXT NOT NULL,
        name         TEXT NOT NULL,
        place        INTEGER NOT NULL DEFAULT 0,
        created_at   TEXT NOT NULL DEFAULT ''
    )
"""
_INDEX_BEFORE = ("CREATE UNIQUE INDEX IF NOT EXISTS idx_about_groups_name "
                 "ON about_groups(user_id, character_id, name COLLATE NOCASE)")


def test_the_facts_kept_before_groups_had_a_skill_are_all_there_under_about_you(ws: Path) -> None:
    user = get_default_user_id(ws)
    with opened(data_db_path(ws)) as conn:
        conn.execute("DROP TABLE about_groups")
        conn.execute(_GROUPS_BEFORE)
        conn.execute(_INDEX_BEFORE)
        for name, facts in {"Work": ["a teacher"], "Films": ["loved Severance", "wants to see Hamnet"]}.items():
            group = conn.execute("INSERT INTO about_groups (user_id, character_id, name) VALUES (?, ?, ?)",
                                 (user, HIRO, name)).lastrowid
            conn.executemany("INSERT INTO about_facts (group_id, fact) VALUES (?, ?)", [(group, f) for f in facts])
        before = conn.execute("SELECT * FROM about_facts ORDER BY id").fetchall()
        conn.commit()
    data_store._initialized.discard(str(ws.resolve()))
    data_store.ensure_data_db(ws)
    assert _by_skill(ws) == {"about_you": {"Work": ["a teacher"], "Films": ["loved Severance", "wants to see Hamnet"]}}
    # Two skills can now use one name, and the version before still opens the database: its own index is a no-op
    _apply(ws, Edits(facts=[FactEdit(skill="Media", group="Films", fact="no crime films")]), fact_skill=_filed)
    with opened(data_db_path(ws)) as conn:
        conn.execute(_INDEX_BEFORE)
        assert conn.execute("SELECT * FROM about_facts ORDER BY id").fetchall()[:3] == before
        conn.commit()
    data_store._initialized.discard(str(ws.resolve()))
    data_store.ensure_data_db(ws)  # and again: nothing more to do
    assert set(_by_skill(ws)) == {"about_you", "media"}


def test_a_fact_already_known_isnt_added_twice(ws: Path) -> None:
    _apply(ws, Edits(facts=[FactEdit(skill="About you", group="Family", fact="Two kids")]))
    done = _apply(ws, Edits(facts=[FactEdit(skill="About you", group="family", fact="two kids")]))
    assert _kinds(done) == [pm.NOT_APPLIED] and done[0]["why"] == "already known"
    assert _about(ws) == {"Family": ["Two kids"]}


# -- edits that can't be applied -------------------------------------------------------------------------------------


def test_an_edit_that_cant_be_applied_is_left_out_and_the_others_are_applied(ws: Path) -> None:
    done = _apply(ws, Edits(
        facts=[FactEdit(id=999, skill="About you", group="Work", fact="a fact of nobody's"),
               FactEdit(skill="About you", group="Work", fact="a real one")],
        items=[_item("no day", matters_until="soon"), _item("a wrong own day", own_date="Thursday"),
               _item("already over", matters_until="2026-12-01"), _item("no such item", id=999),
               _item("a real item")],
        closed_items=[999]))
    assert _kinds(done) == [pm.NOT_APPLIED, pm.FACT_ADDED, pm.NOT_APPLIED, pm.NOT_APPLIED, pm.NOT_APPLIED,
                            pm.NOT_APPLIED, pm.ITEM_ADDED, pm.NOT_APPLIED]
    assert all(d["why"] for d in done if d["kind"] == pm.NOT_APPLIED)
    assert _about(ws) == {"Work": ["a real one"]}
    assert [i.what for i in _items(ws)] == ["a real item"]


# -- the skills' questions --------------------------------------------------------------------------------


def _asked(ws: Path) -> list[tuple[str, str]]:
    return [(e.what, e.ended) for e in skill_records.entries(ws, get_default_user_id(ws), HIRO, skill_records.ABOUT_YOU)]


def test_a_question_the_person_answered_or_refused_is_ended_with_the_edits(ws: Path) -> None:
    me = get_default_user_id(ws)
    age = skill_records.start(ws, me, HIRO, skill_records.ABOUT_YOU, "his age")
    pay = skill_records.start(ws, me, HIRO, skill_records.ABOUT_YOU, "what he earns")
    skill_records.start(ws, me, HIRO, skill_records.ABOUT_YOU, "his weekends")
    done = _apply(ws, Edits(facts=[FactEdit(skill="About you", group="Basics", fact="He is 44")],
                            asks=[AskEdit(id=age.id, ended="answered"), AskEdit(id=pay.id, ended="refused")]))
    assert _kinds(done) == [pm.FACT_ADDED, pm.ASK_ANSWERED, pm.ASK_REFUSED]
    assert [(d["where"], d["what"]) for d in done[1:]] == [(pm.ASKED, "his age"), (pm.ASKED, "what he earns")]
    assert _asked(ws) == [("his age", "answered"), ("what he earns", "refused"), ("his weekends", "")]


def test_a_question_asked_and_ended_in_the_conversation_is_kept_whole_and_once(ws: Path) -> None:
    done = _apply(ws, Edits(asks=[AskEdit(question="  where he grew   up ", ended="answered"),
                                  AskEdit(question="his salary", ended="refused")]))
    assert _kinds(done) == [pm.ASK_ANSWERED, pm.ASK_REFUSED]
    assert _asked(ws) == [("where he grew up", "answered"), ("his salary", "refused")]
    # The same refusal read again keeps one; the same thing still open is the one that ends
    skill_records.start(ws, get_default_user_id(ws), HIRO, skill_records.ABOUT_YOU, "His pets")
    again = _apply(ws, Edits(asks=[AskEdit(question="His Salary", ended="refused"),
                                   AskEdit(question="his pets", ended="answered")]))
    assert _kinds(again) == [pm.NOT_APPLIED, pm.ASK_ANSWERED] and again[0]["why"] == "it is kept already"
    assert _asked(ws) == [("where he grew up", "answered"), ("his salary", "refused"), ("His pets", "answered")]


def test_a_question_that_waits_is_kept_once_under_its_skill_with_when_it_was_asked(ws: Path) -> None:
    me = get_default_user_id(ws)
    known = {"": "about_you", "Media": "media", "Trips": ""}  # Trips is switched off
    asked = [AskEdit(question="his weekends", ended="waiting"), AskEdit(skill="Media", question="a film", ended="waiting"),
             AskEdit(skill="Trips", question="where next", ended="waiting")]
    done = _apply(ws, Edits(asks=asked), ask_skill=lambda named, _else: known[named], asked_at="2026-12-01T18:00:00+00:00")
    assert _kinds(done) == [pm.ASK_WAITING, pm.ASK_WAITING, pm.NOT_APPLIED]
    kept = skill_records.entries(ws, me, HIRO)
    assert [(e.skill, e.what, e.open, e.started_at[:10]) for e in kept] == [
        ("about_you", "his weekends", True, "2026-12-01"), ("media", "a film", True, "2026-12-01")]
    # Read again, it is kept once; a listed one that still waits changes nothing
    again = _apply(ws, Edits(asks=[asked[0], AskEdit(id=kept[1].id, ended="waiting")]), ask_skill=lambda named, _else: known[named],
                   asked_at="2026-12-01T18:00:00+00:00")
    assert _kinds(again) == [pm.NOT_APPLIED] * 2 and len(skill_records.entries(ws, me, HIRO)) == 2


def test_a_question_that_isnt_this_persons_open_one_is_left_out(ws: Path) -> None:
    me = get_default_user_id(ws)
    ended = skill_records.start(ws, me, HIRO, skill_records.ABOUT_YOU, "his age")
    skill_records.end(ws, ended.id, "answered")
    other = skill_records.start(ws, me, "mira", skill_records.ABOUT_YOU, "his work")  # another character's question
    done = _apply(ws, Edits(asks=[AskEdit(id=ended.id, ended="refused"), AskEdit(id=other.id, ended="answered"),
                                  AskEdit(id=999, ended="answered"), AskEdit(ended="refused")]))
    assert _kinds(done) == [pm.NOT_APPLIED] * 4 and all(d["why"] for d in done)
    assert _asked(ws) == [("his age", "answered")]
    assert skill_records.entries(ws, me, "mira", skill_records.ABOUT_YOU)[0].open


def test_an_item_matters_at_least_until_its_own_day(ws: Path) -> None:
    _apply(ws, Edits(items=[_item(own_date="2026-12-20", matters_until="2026-12-10")]))
    assert _items(ws)[0].matters_until == "2026-12-20"


# -- whose they are ----------------------------------------------------------------------------------------------------


def test_a_persons_memories_are_their_own(ws: Path) -> None:
    owner = get_default_user_id(ws)
    with opened(data_db_path(ws)) as conn:
        other = conn.execute("INSERT INTO users (name, created_at, person_id) VALUES ('person:p2', '', 'p2')").lastrowid
        conn.commit()
    _apply(ws, Edits(facts=[FactEdit(skill="About you", group="Work", fact="a teacher")], items=[_item("the school trip")]))
    assert pm.about(ws, other, HIRO) == [] and pm.items(ws, other, HIRO, TODAY) == []
    assert pm.about(ws, owner, "another-character") == [] and pm.items(ws, owner, "another-character", TODAY) == []
    # Another person's edit can't reach them by their ids
    fact = pm.about(ws, owner, HIRO)[0].facts[0]
    item = pm.items(ws, owner, HIRO, TODAY)[0]
    done = _apply(ws, Edits(facts=[FactEdit(id=fact.id, skill="About you", group="Work", fact="changed")],
                            items=[_item("changed", id=item.id)], closed_items=[item.id]), user=other)
    assert _kinds(done) == [pm.NOT_APPLIED] * 3
    assert _about(ws) == {"Work": ["a teacher"]} and [i.what for i in _items(ws)] == ["the school trip"]


# -- the bookmark ------------------------------------------------------------------------------------------------------


def test_the_bookmark_moves_with_the_edits(ws: Path) -> None:
    assert get_read_to(ws, 1) is None
    _apply(ws, Edits(facts=[FactEdit(skill="About you", group="Work", fact="a teacher")]),
           bookmark=pm.Bookmark(1, "u7", "2026-12-06T10:00:00Z"))
    assert get_read_to(ws, 1) == {"last_read_id": "u7", "last_read_at": "2026-12-06T10:00:00Z"}


# -- the owner's corrections -------------------------------------------------------------------------------------------


def _known(ws: Path) -> tuple[int, dict[str, int], dict[str, int]]:
    """The owner's chat user, their groups' ids by name and their facts' ids by words."""
    user = get_default_user_id(ws)
    groups = pm.about(ws, user, HIRO)
    return user, {g.name: g.id for g in groups}, {f.fact: f.id for g in groups for f in g.facts}


def test_a_corrected_fact_keeps_its_day_and_moves_to_its_group(ws: Path) -> None:
    _apply(ws, Edits(facts=[FactEdit(skill="About you", group="Work", fact="a teacher"),
                            FactEdit(skill="About you", group="Likes", fact="tea")]),
           day="2026-12-01")
    user, _groups, facts = _known(ws)
    pm.correct_fact(ws, user, HIRO, facts["a teacher"], fact="  teaches   Arabic ", group="Work")
    assert _about(ws) == {"Work": ["teaches Arabic"], "Likes": ["tea"]}
    assert pm.about(ws, user, HIRO)[0].facts[0].said_on == "2026-12-01"  # the owner's word, not the person's
    # Moved to another group, the one it left goes once empty
    pm.correct_fact(ws, user, HIRO, facts["a teacher"], fact="teaches Arabic", group="likes")
    assert _about(ws) == {"Likes": ["teaches Arabic", "tea"]}  # in the order they were learned


def test_a_fact_that_cant_be_kept_is_refused_in_words(ws: Path) -> None:
    _apply(ws, Edits(facts=[FactEdit(skill="About you", group="Work", fact="a teacher"),
                            FactEdit(skill="About you", group="Work", fact="at a school")]))
    user, _groups, facts = _known(ws)
    with pytest.raises(pm.PersonMemoryError, match="needs its words"):
        pm.correct_fact(ws, user, HIRO, facts["a teacher"], fact="  ", group="Work")
    with pytest.raises(pm.PersonMemoryError, match="at most 300"):
        pm.correct_fact(ws, user, HIRO, facts["a teacher"], fact="x" * 301, group="Work")
    with pytest.raises(pm.PersonMemoryError, match="already holds"):
        pm.correct_fact(ws, user, HIRO, facts["a teacher"], fact="At a school", group="Work")
    with pytest.raises(pm.NotThere):
        pm.correct_fact(ws, user, "another-character", facts["a teacher"], fact="x", group="Work")
    assert _about(ws) == {"Work": ["a teacher", "at a school"]}


def test_a_removed_fact_takes_its_emptied_group(ws: Path) -> None:
    _apply(ws, Edits(facts=[FactEdit(skill="About you", group="Work", fact="a teacher"),
                            FactEdit(skill="About you", group="Likes", fact="tea")]))
    user, _groups, facts = _known(ws)
    pm.remove_fact(ws, user, HIRO, facts["tea"])
    assert _about(ws) == {"Work": ["a teacher"]}
    with pytest.raises(pm.NotThere):
        pm.remove_fact(ws, user, HIRO, facts["tea"])


def test_a_group_is_renamed_or_merged(ws: Path) -> None:
    _apply(ws, Edits(facts=[FactEdit(skill="About you", group="Work", fact="a teacher"),
                            FactEdit(skill="About you", group="Job", fact="A Teacher"),
                            FactEdit(skill="About you", group="Job", fact="at a school"),
                            FactEdit(skill="About you", group="Likes", fact="tea")]))
    user, groups, _facts = _known(ws)
    with pytest.raises(pm.PersonMemoryError, match="merge into it"):
        pm.rename_group(ws, user, HIRO, groups["Job"], "work")
    pm.rename_group(ws, user, HIRO, groups["Likes"], "What she likes")
    # A merge keeps a fact both groups hold once
    pm.merge_group(ws, user, HIRO, groups["Job"], groups["Work"])
    assert _about(ws) == {"Work": ["a teacher", "at a school"], "What she likes": ["tea"]}
    with pytest.raises(pm.PersonMemoryError, match="into itself"):
        pm.merge_group(ws, user, HIRO, groups["Work"], groups["Work"])
    with pytest.raises(pm.NotThere):
        pm.merge_group(ws, user, HIRO, groups["Job"], groups["Work"])


def test_a_corrected_item_keeps_the_day_it_was_last_spoken_of(ws: Path) -> None:
    _apply(ws, Edits(items=[_item()]), day="2026-12-04")
    user, item = get_default_user_id(ws), _items(ws)[0]
    pm.correct_item(ws, user, HIRO, item.id, kind="happened", what="the blood test", weight="major",
                    own_date="2026-12-05", matters_until="2026-12-10", today=TODAY)
    now = _items(ws)[0]
    assert (now.kind, now.what, now.weight, now.own_date, now.matters_until) == (
        "happened", "the blood test", "major", "2026-12-05", "2026-12-10")
    # Corrected to one that happened, it has no outcome to wait for, though its day has passed
    assert now.last_spoken_of == "2026-12-04" and now.state == pm.LIVE
    # Its date taken away, it is live again; it matters at least until its own day
    pm.correct_item(ws, user, HIRO, item.id, kind="coming", what="the blood test", weight="major",
                    own_date="2026-12-20", matters_until="2026-12-10", today=TODAY)
    assert (_items(ws)[0].state, _items(ws)[0].matters_until) == (pm.LIVE, "2026-12-20")


@pytest.mark.parametrize(("change", "words"), [
    ({"what": " "}, "needs its words"),
    ({"kind": "soon"}, "happened, is coming or is going on"),
    ({"weight": "huge"}, "minor, normal or major"),
    ({"own_date": "tomorrow"}, "date isn't a day"),
    ({"matters_until": ""}, "stops mattering isn't a day"),
    ({"matters_until": "2026-12-05"}, "has passed"),
])
def test_an_item_that_cant_be_kept_is_refused_in_words(ws: Path, change: dict[str, str], words: str) -> None:
    _apply(ws, Edits(items=[_item()]))
    item = _items(ws)[0]
    fields = {"kind": "coming", "what": "the test", "weight": "normal", "own_date": "", "matters_until": "2026-12-12"}
    with pytest.raises(pm.PersonMemoryError, match=words):
        pm.correct_item(ws, get_default_user_id(ws), HIRO, item.id, **{**fields, **change}, today=TODAY)
    assert _items(ws) == [item]


def test_a_removed_item_is_gone_and_one_past_its_day_cant_be_reached(ws: Path) -> None:
    _apply(ws, Edits(items=[_item("the trip"), _item("the exam")]))
    user = get_default_user_id(ws)
    trip = next(i for i in _items(ws) if i.what == "the trip")
    pm.remove_item(ws, user, HIRO, trip.id, TODAY)
    assert [i.what for i in _items(ws)] == ["the exam"]
    exam = _items(ws)[0]
    with pytest.raises(pm.NotThere):
        pm.remove_item(ws, user, HIRO, exam.id, "2026-12-13")  # its day passed: the list no longer shows it
    with pytest.raises(pm.NotThere):
        pm.remove_item(ws, user, "another-character", exam.id, TODAY)


# -- both voices (Mind B, phase 9) -------------------------------------------------------------------------------------


@pytest.mark.parametrize(("before", "day", "after"), [
    (("", "", 0), "2026-12-13", ("2026-12-13", "2026-12-13", 1)),  # the first day
    (("2026-12-13", "2026-12-13", 1), "2026-12-13", ("2026-12-13", "2026-12-13", 1)),  # the same day: not again
    (("2026-12-13", "2026-12-13", 1), "2026-12-17", ("2026-12-13", "2026-12-17", 2)),  # another day
    (("2026-12-13", "2026-12-17", 2), "2026-12-15", ("2026-12-13", "2026-12-17", 2)),  # a day before the last
    (("2026-12-13", "2026-12-17", 2), "", ("2026-12-13", "2026-12-17", 2)),  # no day
])
def test_one_voice_counts_days_not_messages(before: tuple[str, str, int], day: str,
                                             after: tuple[str, str, int]) -> None:
    assert pm.counted(*before, day) == after


def test_who_spoke_of_a_thing_counts_each_voice_on_its_own(ws: Path) -> None:
    _apply(ws, Edits(items=[_item("the gift for Dina", matters_until="2026-12-21", character_too=True)],
                     facts=[FactEdit(skill="About you", group="Family", fact="Wife is Dina")]), day="2026-12-13", today="2026-12-13")
    gift, wife = _items(ws, "2026-12-13")[0], pm.about(ws, get_default_user_id(ws), HIRO)[0].facts[0]
    assert (gift.said_on, gift.last_spoken_of, gift.person_days) == ("2026-12-13", "2026-12-13", 1)
    assert (gift.hiro_first, gift.hiro_last, gift.hiro_days) == ("2026-12-13", "2026-12-13", 1)  # Hiro spoke too
    assert (wife.person_days, wife.hiro_days) == (1, 0)
    # Hiro brings the gift up on three more days; twice in one day counts once. Neither voice clears the other.
    for day in ("2026-12-15", "2026-12-15", "2026-12-16", "2026-12-17"):
        done = _apply(ws, Edits(spoke_of=[SpokeOf(thing="item", id=gift.id, who="character")]), day=day, today=day)
        assert _kinds(done) == [pm.CHARACTER_SPOKE_OF] and done[0]["what"] == "the gift for Dina"
    gift = _items(ws, "2026-12-18")[0]
    assert (gift.hiro_first, gift.hiro_last, gift.hiro_days) == ("2026-12-13", "2026-12-17", 4)
    assert (gift.said_on, gift.last_spoken_of, gift.person_days) == ("2026-12-13", "2026-12-13", 1)
    assert pm.spoken_words(gift, person="Sherif", character="you", today=pm.Date(2026, 12, 18)) == (
        "Sherif spoke of it on 1 day (Dec 13) · you on 4 days, last Dec 17")
    # The person speaking of a thing with nothing new counts too, on a fact as on an item
    done = _apply(ws, Edits(spoke_of=[SpokeOf(thing="item", id=gift.id, who="person"),
                                      SpokeOf(thing="fact", id=wife.id, who="person")]),
                  day="2026-12-18", today="2026-12-18")
    assert _kinds(done) == [pm.PERSON_SPOKE_OF, pm.PERSON_SPOKE_OF] and done[1]["where"] == "Family"
    assert _items(ws, "2026-12-18")[0].last_spoken_of == "2026-12-18"
    wife = pm.about(ws, get_default_user_id(ws), HIRO)[0].facts[0]
    assert (wife.said_on, wife.last_spoken_of, wife.person_days) == ("2026-12-13", "2026-12-18", 2)


def test_a_changed_fact_keeps_the_first_day_it_was_said(ws: Path) -> None:
    _apply(ws, Edits(facts=[FactEdit(skill="About you", group="Work", fact="a teacher")]), day="2026-12-01")
    fact_id = pm.about(ws, get_default_user_id(ws), HIRO)[0].facts[0].id
    _apply(ws, Edits(facts=[FactEdit(id=fact_id, skill="About you", group="Work", fact="teaches Arabic", character_too=True)]),
           day="2026-12-05")
    fact = pm.about(ws, get_default_user_id(ws), HIRO)[0].facts[0]
    assert (fact.said_on, fact.last_spoken_of, fact.person_days, fact.hiro_days) == ("2026-12-01", "2026-12-05", 2, 1)


def test_the_person_speaking_of_an_item_again_keeps_it_past_the_size(ws: Path) -> None:
    _apply(ws, Edits(items=[_item("the exam"), _item("the trip")]), day="2026-12-01", today="2026-12-01")
    exam = next(i for i in _items(ws, "2026-12-01") if i.what == "the exam")
    _apply(ws, Edits(spoke_of=[SpokeOf(thing="item", id=exam.id, who="person")]), day="2026-12-03",
           today="2026-12-03")
    done = _apply(ws, Edits(items=[_item("the move")]), day="2026-12-04", today="2026-12-04", size=2)
    assert {d["what"] for d in done if d["kind"] == pm.ITEM_LEFT} == {"the trip"}


def test_spoken_of_that_isnt_this_persons_is_left_out(ws: Path) -> None:
    _apply(ws, Edits(items=[_item("the exam")]))
    exam = _items(ws)[0]
    _apply(ws, Edits(closed_items=[exam.id]))
    done = _apply(ws, Edits(spoke_of=[SpokeOf(thing="item", id=exam.id, who="person"),
                                      SpokeOf(thing="fact", id=999, who="character")]))
    assert _kinds(done) == [pm.NOT_APPLIED, pm.NOT_APPLIED]
    assert done[0]["why"] == f"no item {exam.id} on this person's mind" and done[1]["why"] == "no fact 999 of this person's"


@pytest.mark.parametrize(("weight", "until"), [("minor", "2026-12-09"), ("normal", "2026-12-13"),
                                                ("major", "2026-12-27")])
def test_how_long_something_that_happened_stays_is_set_by_its_weight(ws: Path, weight: str, until: str) -> None:
    # The day the AI gave is not used: one event is kept as long in every run
    _apply(ws, Edits(items=[ItemEdit(kind="happened", what="the review went well", weight=weight,
                                     matters_until="2027-03-01")]))
    assert _items(ws)[0].matters_until == until


def test_the_short_form_names_each_voice() -> None:
    fact = Fact(id=1, fact="Wife is Dina", said_on="2026-12-10", last_spoken_of="2026-12-17", person_days=2)
    today = pm.Date(2026, 12, 18)
    assert pm.spoken_words(fact, person="Sherif", character="you", today=today, short=True) == (
        "Sherif: 2 days, last Dec 17 · you: not yet")
    assert pm.spoken_words(fact, person="Sherif", character="Hiro", today=pm.Date(2027, 1, 2)) == (
        "Sherif spoke of it on 2 days, last Dec 17, 2026 · Hiro not yet")
    assert pm.spoken_words(Fact(id=2, fact="Likes tea"), person="Sherif", character="you", today=today) == ""


def test_what_was_kept_before_days_were_counted_gets_its_count_once(ws: Path) -> None:
    user = get_default_user_id(ws)
    with opened(data_db_path(ws)) as conn:
        group = conn.execute("INSERT INTO about_groups (user_id, character_id, name) VALUES (?, ?, 'Work')",
                             (user, HIRO)).lastrowid
        conn.execute("INSERT INTO about_facts (group_id, fact, said_on) VALUES (?, 'a teacher', '2026-12-01')",
                     (group,))
        conn.execute("INSERT INTO short_term_items (user_id, character_id, kind, what, said_on, last_spoken_of, "
                     "matters_until) VALUES (?, ?, 'coming', 'the exam', '2026-12-01', '2026-12-04', '2026-12-30')",
                     (user, HIRO))
        conn.execute("INSERT INTO short_term_items (user_id, character_id, kind, what, said_on, last_spoken_of, "
                     "matters_until) VALUES (?, ?, 'coming', 'the trip', '2026-12-02', '2026-12-02', '2026-12-30')",
                     (user, HIRO))
        assert pm.count_old_days(conn) == 3
        assert pm.count_old_days(conn) == 0  # once
        conn.commit()
    fact = pm.about(ws, user, HIRO)[0].facts[0]
    assert (fact.last_spoken_of, fact.person_days) == ("2026-12-01", 1)
    assert {i.what: i.person_days for i in _items(ws)} == {"the exam": 2, "the trip": 1}



def test_each_mention_counts_on_the_day_of_its_line(ws: Path) -> None:
    """Two starts on Monday and Tuesday, read together on Thursday, are two days (Mind B, phase 9)."""
    _apply(ws, Edits(items=[_item("the gift", matters_until="2026-12-21")]), day="2026-12-13", today="2026-12-13")
    gift = _items(ws, "2026-12-13")[0]
    _apply(ws, Edits(spoke_of=[SpokeOf(thing="item", id=gift.id, who="character", on="2026-12-16"),
                               SpokeOf(thing="item", id=gift.id, who="character", on="2026-12-15")]),
           since="2026-12-15", day="2026-12-17", today="2026-12-17")
    gift = _items(ws, "2026-12-17")[0]
    assert (gift.hiro_first, gift.hiro_last, gift.hiro_days) == ("2026-12-15", "2026-12-16", 2)


@pytest.mark.parametrize(("on", "counted_on"), [
    ("2026-12-15", "2026-12-15"), ("", "2026-12-17"), ("not a day", "2026-12-17"),
    ("2026-12-10", "2026-12-17"),  # before the exchanges read
    ("2026-12-20", "2026-12-17"),  # after them
])
def test_a_mention_outside_the_days_read_counts_on_the_last(on: str, counted_on: str) -> None:
    assert pm.spoken_on(on, since="2026-12-14", day="2026-12-17") == counted_on
