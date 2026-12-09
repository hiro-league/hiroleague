"""Skills (Hiro Row 1 - Mind B): the registry and the skill a conversation has in use.

- A skill is a folder with one text file: its name, when it applies, then its text. The built-in ones and the
  house's are found together; a file that can't be read is left out with one WARNING and the others stand.
- A skill's status line is built by the code its file names, from its record; a name no code builds, or code that
  fails, gives no status and a line in the log.
- The skill in use is read from the chat: the newest skill_read that ran, until Hiro puts it down (the tool naming no
  skill), takes up another, or the conversation goes quiet. A call that didn't run changes nothing.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from hirocli.domain.skill_records import Entry
from hirocli.runtime.agent_graph.graph_kit import tool_args_one_line
from hirocli.services.skills import registry
from hirocli.services.skills.in_use import SKILL_PARAM, TOOL_NAME, in_use_from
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


# -- the skill in use, read from the chat -----------------------------------------------------------------------------

SKILLS = [Skill("about_you", "About you", "w", "text"), Skill("wind_down", "Evening wind-down", "w", "text")]
NOW = datetime(2026, 12, 9, 20, 0, tzinfo=UTC)
QUIET = timedelta(minutes=120)


def _call(skill: str | None, status: str = "completed", name: str = TOOL_NAME) -> dict[str, Any]:
    """A tool call as a turn keeps it on its person's message (graph_event_subscriber)."""
    args = {} if skill is None else {SKILL_PARAM: skill}
    return {"id": "c", "name": name, "status": status, "args": tool_args_one_line(args)}


def _said(minutes_ago: int, *calls: dict[str, Any]) -> dict[str, Any]:
    return {"sender_type": "user", "created_at": (NOW - timedelta(minutes=minutes_ago)).isoformat(),
            "metadata": {"agent": {"tools": list(calls)}}}


def _hiro(minutes_ago: int) -> dict[str, Any]:
    return {"sender_type": "agent", "created_at": (NOW - timedelta(minutes=minutes_ago)).isoformat(), "metadata": {}}


def _in_use(*rows: dict[str, Any]) -> str:
    skill = in_use_from(list(rows), SKILLS, NOW, QUIET)
    return skill.id if skill is not None else ""


def test_a_skill_hiro_read_stays_in_use_through_the_conversation() -> None:
    assert _in_use(_said(50, _call("About you")), _hiro(49), _said(20), _hiro(19), _said(5), _hiro(4)) == "about_you"


def test_with_no_skill_read_none_is_in_use() -> None:
    assert _in_use(_said(20, _call("x", name="reminder_find")), _hiro(19)) == ""
    assert _in_use() == ""


def test_naming_no_skill_puts_the_skill_down() -> None:
    assert _in_use(_said(50, _call("About you")), _hiro(49), _said(20, _call(None)), _hiro(19)) == ""
    assert _in_use(_said(50, _call("About you")), _hiro(49), _said(20, _call("")), _hiro(19)) == ""


def test_taking_up_another_skill_replaces_the_one_in_use() -> None:
    assert _in_use(_said(50, _call("About you")), _hiro(49), _said(20, _call("wind_down")), _hiro(19)) == "wind_down"
    # within one turn, the last call counts
    assert _in_use(_said(20, _call("About you"), _call(None), _call("Evening wind-down"))) == "wind_down"
    assert _in_use(_said(20, _call("Evening wind-down"), _call(None))) == ""


def test_a_conversation_gone_quiet_puts_the_skill_down() -> None:
    # read 3 hours ago, nothing said since: the silence put it down
    assert _in_use(_said(180, _call("About you")), _hiro(179)) == ""
    # a silence in the middle counts too, however lively the talk since
    assert _in_use(_said(400, _call("About you")), _hiro(399), _said(30), _hiro(29), _said(5), _hiro(4)) == ""
    # a long talk with no silence longer than the gap keeps it
    assert _in_use(_said(300, _call("About you")), _hiro(200), _said(100), _hiro(5)) == "about_you"


@pytest.mark.parametrize("status", ["refused", "failed", "cut"])
def test_a_call_that_didnt_run_changes_nothing(status: str) -> None:
    assert _in_use(_said(50, _call("About you")), _hiro(49), _said(20, _call(None, status)), _hiro(19)) == "about_you"
    assert _in_use(_said(20, _call("About you", status)), _hiro(19)) == ""


def test_a_name_that_is_no_skill_changes_nothing() -> None:
    assert _in_use(_said(50, _call("About you")), _hiro(49), _said(20, _call("the news")), _hiro(19)) == "about_you"


def test_a_skill_that_is_gone_is_no_longer_in_use() -> None:
    assert in_use_from([_said(20, _call("About you"))], SKILLS[1:], NOW, QUIET) is None


def test_a_record_that_cant_be_read_is_no_call() -> None:
    broken = {"id": "c", "name": TOOL_NAME, "status": "completed", "args": '{"skill":"About yo...'}
    assert _in_use(_said(50, _call("About you")), _hiro(49), _said(20, broken, "not a record")) == "about_you"
    assert _in_use({"sender_type": "user", "created_at": "", "metadata": None}) == ""


# -- a conversation Hiro started -----------------------------------------------------------------------------------------


def _start(minutes_ago: int, skill: str = "") -> dict[str, Any]:
    """A message Hiro wrote first, with its stamp (the skill it follows, or none)."""
    return {"sender_type": "agent", "created_at": (NOW - timedelta(minutes=minutes_ago)).isoformat(),
            "metadata": {"said": {"kind": "started", "stamp": {"skill": skill, "intent": "x"}}}}


def test_a_conversation_hiro_started_with_a_skill_has_it_in_use_however_late_the_answer() -> None:
    late = int(QUIET.total_seconds() // 60) * 5
    assert _in_use(_start(late, "about_you")) == "about_you"
    assert _in_use(_start(late, "about_you"), _said(2), _hiro(1)) == "about_you"


def test_a_start_with_no_skill_puts_none_in_use_and_ends_what_came_before() -> None:
    assert _in_use(_said(50, _call("About you")), _hiro(49), _start(30)) == ""


def test_hiro_puts_down_the_skill_he_started_with() -> None:
    assert _in_use(_start(30, "about_you"), _said(5, _call(None)), _hiro(4)) == ""
