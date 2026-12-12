"""Skills (Hiro Row 1 - Mind B): the registry and the skill a conversation has in use.

- A skill is a folder with one text file: its name, when it applies, then its text. The built-in ones and the
  house's are found together; a file that can't be read is left out with one WARNING and the others stand.
- A skill's status line is built by the code its file names, from its record; a name no code builds, or code that
  fails, gives no status and a line in the log.
- The skills a conversation loaded are the marks on its messages: a turn's mark on its person's message, a
  conversation Hiro started with a skill by its stamp. A conversation runs between two quiet gaps, or from Hiro's
  start on. A skill's last use with the person reads from the same marks, as the skills list says it.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from hirocli.domain.skill_records import Entry
from hirocli.runtime.agent_graph.graph_kit import tool_args_one_line
from hirocli.services.skills import registry
from hirocli.services.skills.loaded import (
    MARK_KEY,
    SKILL_PARAM,
    TOOL_NAME,
    LastUse,
    conversation_start,
    last_used_words,
    last_uses_in,
    loaded_from,
    named_in,
)
from hirocli.services.skills.registry import Skill, SkillFileError, Standing

ABOUT_YOU = (
    "name: About you\n"
    "when: you want to know the person better, or they are telling you\n"
    "      about themselves\n"
    "status: asked\n"
    "\n"
    "A friend learns someone over months.\n"
    "\n"
    "Ask the one thing a friend would be curious about next.\n"
)
WIND_DOWN = "name: Evening wind-down\nwhen: it is late and the person is still up\n\nKeep it short and calm.\n"


def _skill(root: Path, skill_id: str, text: str) -> None:
    (root / skill_id).mkdir(parents=True)
    (root / skill_id / registry.SKILL_FILE).write_text(text, encoding="utf-8")


@pytest.fixture
def no_built_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The built-in skills' folder, empty and the test's own."""
    root = tmp_path / "built-in"
    root.mkdir()
    monkeypatch.setattr(registry, "BUILT_IN_DIR", root)
    return root


# -- a skill's file --------------------------------------------------------------------------------------------------


def test_a_skill_file_is_its_name_when_it_applies_then_its_text() -> None:
    skill = registry.parse("about_you", ABOUT_YOU)
    assert skill.name == "About you" and skill.status == "asked"
    assert skill.when == "you want to know the person better, or they are telling you about themselves"
    assert skill.text.startswith("A friend learns") and skill.text.endswith("curious about next.")
    assert "\n\n" in skill.text  # its own paragraphs stay


@pytest.mark.parametrize("raw, says", [
    ("when: sometimes\n\nText.", "no name"),
    ("name: A\n\nText.", "no when"),
    ("name: A\nwhen: sometimes\n\n  \n", "no text"),
    ("name: A\nwhen: sometimes\ncolour: blue\n\nText.", "'colour: blue' is none of"),
    ("Just some words.\n\nText.", "is none of"),
])
def test_a_file_that_is_no_skill_says_what_is_missing(raw: str, says: str) -> None:
    with pytest.raises(SkillFileError, match=says):
        registry.parse("a", raw)


def test_the_built_in_skills_and_the_houses_are_found_together_in_id_order(tmp_path: Path, no_built_in: Path) -> None:
    _skill(no_built_in, "about_you", ABOUT_YOU)
    _skill(registry.house_dir(tmp_path), "wind_down", WIND_DOWN)
    found = registry.load(tmp_path)
    assert [(s.id, s.name, s.built_in) for s in found] == [("about_you", "About you", True),
                                                          ("wind_down", "Evening wind-down", False)]


def test_with_no_skills_folder_there_are_no_skills(tmp_path: Path, no_built_in: Path) -> None:
    assert registry.load(tmp_path) == []


def test_a_skill_that_cant_be_read_is_left_out_with_one_warning_and_the_others_stand(
    tmp_path: Path, no_built_in: Path, caplog: pytest.LogCaptureFixture
) -> None:
    house = registry.house_dir(tmp_path)
    _skill(house, "wind_down", WIND_DOWN)
    _skill(house, "broken", "name: Broken\n\nNo when.")
    _skill(house, "Bad Name", WIND_DOWN)
    (house / "notes").mkdir()  # a folder with no skill file is no skill, and no problem
    caplog.set_level(logging.WARNING, logger="SKILLS")
    assert [s.id for s in registry.load(tmp_path)] == ["wind_down"]
    warned = sorted(r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)
    assert len(warned) == 2
    assert "the skill Bad Name (the house's) can't be read" in warned[0] and "lower-case" in warned[0]
    assert "the skill broken (the house's) can't be read" in warned[1] and "it has no when" in warned[1]


def test_a_houses_skill_under_a_built_in_ones_id_is_left_out(
    tmp_path: Path, no_built_in: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _skill(no_built_in, "about_you", ABOUT_YOU)
    _skill(registry.house_dir(tmp_path), "about_you", WIND_DOWN)
    caplog.set_level(logging.WARNING, logger="SKILLS")
    assert [(s.name, s.built_in) for s in registry.load(tmp_path)] == [("About you", True)]
    assert any("has a built-in skill's name" in r.getMessage() for r in caplog.records)


def test_hiro_names_a_skill_by_its_name_or_its_id_however_it_writes_it() -> None:
    skills = [registry.parse("about_you", ABOUT_YOU), registry.parse("wind_down", WIND_DOWN)]
    for wanted in ("About you", "about you", "about_you", " ABOUT-YOU "):
        assert registry.find(skills, wanted) is skills[0], wanted
    assert registry.find(skills, "Evening wind-down") is skills[1]
    assert registry.find(skills, "the news") is None and registry.find(skills, "") is None


# -- the index line and the status ------------------------------------------------------------------------------------


def _entry(what: str, ended: str = "") -> Entry:
    return Entry(id=1, user_id=1, character_id="hiro", skill="about_you", what=what, started_at="", ended=ended,
                 ended_at="")


def _open_count(standing: Standing) -> str:
    still = sum(1 for e in standing.record if e.open)
    return f"{still} question(s) open." if still else ""


def test_a_skills_line_is_its_name_when_it_applies_and_its_status() -> None:
    skill = registry.parse("wind_down", WIND_DOWN)
    assert registry.index_line(skill) == "Evening wind-down: it is late and the person is still up."
    assert registry.index_line(skill, "Done tonight.") == (
        "Evening wind-down: it is late and the person is still up. Done tonight.")


def test_a_status_is_built_by_the_code_the_skill_names_from_its_record(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "_STATUS", {})
    registry.register_status("asked", _open_count)
    skill = registry.parse("about_you", ABOUT_YOU)
    asked = Standing(record=[_entry("his age"), _entry("his work", "answered")])
    assert registry.status_line(skill, asked) == "1 question(s) open."
    assert registry.status_line(skill, Standing()) == ""
    assert registry.status_line(registry.parse("wind_down", WIND_DOWN), Standing(record=[_entry("x")])) == ""  # no record


def test_a_status_no_code_builds_shows_none_with_a_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(registry, "_STATUS", {})
    caplog.set_level(logging.WARNING, logger="SKILLS")
    assert registry.status_line(registry.parse("about_you", ABOUT_YOU), Standing()) == ""
    assert [r.levelno for r in caplog.records] == [logging.WARNING]
    assert "names the status 'asked', which no code builds" in caplog.records[0].getMessage()


def _fails(record: Any) -> str:
    raise RuntimeError("boom")


def test_status_code_that_fails_shows_none_with_an_error_and_its_traceback(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(registry, "_STATUS", {"asked": _fails})
    caplog.set_level(logging.WARNING, logger="SKILLS")
    assert registry.status_line(registry.parse("about_you", ABOUT_YOU), Standing()) == ""
    assert [r.levelno for r in caplog.records] == [logging.ERROR] and caplog.records[0].exc_info is not None


def test_the_skills_follow_memorys_own_setting() -> None:
    from hirocli.domain.preferences import WorkspacePreferences

    prefs = WorkspacePreferences()
    assert registry.on(prefs) is prefs.memory.enabled
    prefs.memory.enabled = False
    assert registry.on(prefs) is False and registry.on(None) is False


# -- the skills a conversation loaded, from its marks ------------------------------------------------------------------

SKILLS = [Skill("about_you", "About you", "w", "text"), Skill("wind_down", "Evening wind-down", "w", "text")]
NOW = datetime(2026, 12, 9, 20, 0, tzinfo=UTC)
QUIET = timedelta(minutes=120)


def _said(minutes_ago: int, *loaded: str) -> dict[str, Any]:
    """A message of the person's, with the mark its turn left: the skills it loaded."""
    meta: dict[str, Any] = {MARK_KEY: list(loaded)} if loaded else {}
    return {"external_id": f"m{minutes_ago}", "sender_type": "user",
            "created_at": (NOW - timedelta(minutes=minutes_ago)).isoformat(), "metadata": meta}


def _hiro(minutes_ago: int) -> dict[str, Any]:
    return {"sender_type": "agent", "created_at": (NOW - timedelta(minutes=minutes_ago)).isoformat(), "metadata": {}}


def _start(minutes_ago: int, skill: str = "") -> dict[str, Any]:
    """A message Hiro wrote first, with its stamp (the skill it spoke with, or none)."""
    return {"sender_type": "agent", "created_at": (NOW - timedelta(minutes=minutes_ago)).isoformat(),
            "metadata": {"said": {"kind": "started", "stamp": {"skill": skill, "intent": "x"}}}}


def _loaded(*rows: dict[str, Any]) -> list[str]:
    return [s.id for s in loaded_from(list(rows), SKILLS, NOW, QUIET)]


def test_a_skill_a_turn_loaded_stays_loaded_through_the_conversation() -> None:
    assert _loaded(_said(50, "about_you"), _hiro(49), _said(20), _hiro(19), _said(5), _hiro(4)) == ["about_you"]
    assert _loaded(_said(20), _hiro(19)) == [] and _loaded() == []


def test_a_conversation_loads_several_skills_each_once_in_the_order_loaded() -> None:
    assert _loaded(_said(50, "wind_down", "about_you"), _hiro(49), _said(20, "about_you"), _hiro(19)) == [
        "wind_down", "about_you"]


def test_the_set_ends_with_the_conversation_at_a_quiet_gap() -> None:
    # loaded 3 hours ago, nothing said since: the conversation has ended
    assert _loaded(_said(180, "about_you"), _hiro(179)) == []
    # a silence in the middle ends it too, however lively the talk since
    assert _loaded(_said(400, "about_you"), _hiro(399), _said(30), _hiro(29), _said(5, "wind_down")) == ["wind_down"]
    # a long talk with no silence longer than the gap keeps it
    assert _loaded(_said(300, "about_you"), _hiro(200), _said(100), _hiro(5)) == ["about_you"]


def test_a_conversation_hiro_started_with_a_skill_has_it_loaded_by_its_stamp_however_late_the_answer() -> None:
    late = int(QUIET.total_seconds() // 60) * 5
    assert _loaded(_start(late, "about_you")) == ["about_you"]
    assert _loaded(_start(late, "about_you"), _said(2, "wind_down"), _hiro(1)) == ["about_you", "wind_down"]


def test_hiros_start_begins_a_new_conversation() -> None:
    assert _loaded(_said(50, "about_you"), _hiro(49), _start(30)) == []
    assert _loaded(_said(50, "about_you"), _hiro(49), _start(30, "wind_down")) == ["wind_down"]
    rows = [_said(50), _hiro(49), _start(30), _said(2)]
    assert conversation_start(rows, NOW, QUIET) == 2
    assert conversation_start(rows[:2], NOW + timedelta(hours=5), QUIET) == 2  # gone quiet since: nothing goes on


def test_a_mark_naming_no_skill_there_is_is_left_out() -> None:
    assert loaded_from([_said(20, "about_you")], SKILLS[1:], NOW, QUIET) == []
    assert _loaded(_said(20, "the_news"), {"sender_type": "user", "created_at": "", "metadata": None}) == []
    # the mark is a person's message's: Hiro's own reply holds none
    assert _loaded({**_hiro(10), "metadata": {MARK_KEY: ["about_you"]}}) == []


def _call(skill: str | None, status: str = "completed", name: str = TOOL_NAME) -> dict[str, Any]:
    """A tool call as a turn keeps it on its person's message (graph_event_subscriber)."""
    args = {} if skill is None else {SKILL_PARAM: skill}
    return {"id": "c", "name": name, "status": status, "args": tool_args_one_line(args)}


@pytest.mark.parametrize("call, named", [
    (_call("About you"), "About you"),
    (_call("About you", "refused"), ""),
    (_call("About you", "cut"), ""),
    (_call("About you", name="reminder_find"), ""),
    ({"id": "c", "name": TOOL_NAME, "status": "completed", "args": '{"skill":"About yo...'}, ""),
    ("not a record", ""),
])
def test_a_kept_read_names_its_skill_only_when_it_ran(call: Any, named: str) -> None:
    assert named_in(call) == named


# -- a skill's last use with the person ---------------------------------------------------------------------------------


def test_a_skills_last_use_is_its_newest_mark_in_a_reply_or_in_a_start() -> None:
    uses = last_uses_in([_start(3000, "about_you"), _said(2000, "about_you", "wind_down"), _start(100, "about_you")])
    assert uses["about_you"] == LastUse(NOW - timedelta(minutes=100), started=True)
    assert uses["wind_down"] == LastUse(NOW - timedelta(minutes=2000), started=False)
    assert last_uses_in([_said(5), _start(4), _hiro(3)]) == {}


def test_the_last_use_reads_as_a_day_and_where() -> None:
    noon = datetime(2026, 12, 10, 12, 0).astimezone()  # the house's time
    today = date(2026, 12, 12)
    assert last_used_words(LastUse(noon), today) == "Dec 10, in a reply"
    assert last_used_words(LastUse(noon - timedelta(days=6), started=True), today) == (
        "Dec 4, in a conversation you started")
    assert last_used_words(LastUse(noon - timedelta(days=365)), today) == "Dec 10, 2025, in a reply"
    assert last_used_words(None, today) == "not yet"
