"""Skills (Hiro Row 1 - Mind B): the registry and the skill a conversation has in use.

- A skill is a folder with one text file: its name, when it applies, then its text. The built-in ones and the
  house's are found together; a file that can't be read is left out with one WARNING and the others stand.
- Hiro is offered every skill but those the owner switched off.
- A kept call of the skills' tools names its skill only when it ran.

Which skills are in use is ``test_uses.py``; a skill's status line is ``test_status.py``.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest

from hirocli.runtime.agent_graph.graph_kit import tool_args_one_line
from hirocli.services.skills import registry
from hirocli.services.skills.loaded import LEAVE_TOOL_NAME, SKILL_PARAM, TOOL_NAME, named_in
from hirocli.services.skills.registry import SkillFileError

ABOUT_YOU = (
    "name: About you\n"
    "when: you want to know the person better, or they are telling you\n"
    "      about themselves\n"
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
    assert skill.name == "About you"
    assert skill.when == "you want to know the person better, or they are telling you about themselves"
    assert skill.text.startswith("A friend learns") and skill.text.endswith("curious about next.")
    assert "\n\n" in skill.text  # its own paragraphs stay
    assert skill.keep == ""  # it may say what is worth remembering for it, or nothing
    kept = registry.parse("media", "name: Media\nwhen: films: any\nkeep: what they watched\n  and why\n\nText.")
    assert (kept.when, kept.keep, kept.text) == ("films: any", "what they watched and why", "Text.")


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


# -- the index line and the switch ------------------------------------------------------------------------------------


def test_a_skills_line_is_its_name_when_it_applies_and_its_status() -> None:
    skill = registry.parse("wind_down", WIND_DOWN)
    assert registry.index_line(skill) == "Evening wind-down: it is late and the person is still up."
    assert registry.index_line(skill, "Done tonight.") == (
        "Evening wind-down: it is late and the person is still up. Done tonight.")


def test_hiro_has_every_skill_but_those_switched_off(tmp_path: Path, no_built_in: Path) -> None:
    from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime

    _skill(no_built_in, "about_you", ABOUT_YOU)
    _skill(registry.house_dir(tmp_path), "wind_down", WIND_DOWN)
    WorkspacePreferencesRuntime(tmp_path).update_many({"chat.skills_off": ["about_you", "one_long_gone"]})
    assert [s.id for s in registry.for_hiro(tmp_path)] == ["wind_down"]
    assert [s.id for s in registry.load(tmp_path)] == ["about_you", "wind_down"]  # the owner still sees both


def test_long_term_memorys_switch_doesnt_reach_the_skills(tmp_path: Path, no_built_in: Path) -> None:
    from hirocli.runtime.preferences_runtime import WorkspacePreferencesRuntime

    _skill(no_built_in, "about_you", ABOUT_YOU)
    WorkspacePreferencesRuntime(tmp_path).update_many({"memory.enabled": False})
    assert [s.id for s in registry.for_hiro(tmp_path)] == ["about_you"]


# -- a kept read ------------------------------------------------------------------------------------------------------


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


def test_a_kept_leave_is_told_from_a_read() -> None:
    left = _call("About you", name=LEAVE_TOOL_NAME)
    assert named_in(left) == "" and named_in(left, LEAVE_TOOL_NAME) == "About you"
