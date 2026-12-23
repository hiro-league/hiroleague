"""The owner's switch for a whole feature (Hiro Row 1 - Mind A review, reminders first): one check, ``feature_on``,
that Hiro's tools, the admin's routes and menu, and the feature's background work all follow. Off, a feature grants
nothing to anyone, the owner included; its tools have no switch of their own."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from pathlib import Path

import pytest
from hiro_commons.timestamps import utc_now

from hirocli.admin_svelte.route_rules import ADMIN_RULES, rule_allows, rule_for
from hirocli.admin_svelte.routes.preferences import hiro_tool_views
from hirocli.domain import reminders as store
from hirocli.domain import wake_ups
from hirocli.domain.access import AdminAccess
from hirocli.domain.core_features import admin_levels
from hirocli.domain.data_store import ensure_data_db, get_default_user_id
from hirocli.domain.features import feature_on, owner_off
from hirocli.domain.preferences import WorkspacePreferences
from hirocli.domain.preferences.io import save_preferences
from hirocli.domain.reminders import KEEPER, ReminderFields, due_purpose
from hirocli.runtime.agent_manager import tools_offered
from hirocli.runtime.preferences_runtime import features_off
from hirocli.services.reminders.keeper import ReminderKeeper
from hirocli.tools import all_tools
from hirocli.tools.registry import ToolRegistry
from hirocli.tools.rights import Acting


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ensure_data_db(tmp_path)
    return tmp_path


def _switch(ws: Path, *off: str) -> None:
    prefs = WorkspacePreferences()
    prefs.features.off = list(off)
    save_preferences(ws, prefs)


def _owner(ws: Path) -> Acting:
    return Acting(person_id="p-owner", name="Misho", user_id=get_default_user_id(ws), owner=True, workspace_path=ws)


def test_only_a_feature_the_ledger_lets_the_owner_switch_is_switched_off() -> None:
    assert owner_off(["reminders", "devices", "nothing"]) == frozenset({"reminders"})
    assert not feature_on("reminders", ["reminders"]) and feature_on("reminders", [])
    assert feature_on("devices", ["devices"])  # the ledger's own; the owner doesn't switch it


def test_reminders_off_takes_hiros_reminders_tools_from_every_turn_the_owners_too(ws: Path) -> None:
    registry = ToolRegistry()
    registry.register_all(all_tools())
    assert {"reminder_keep", "reminder_find"} <= set(tools_offered(registry, _owner(ws), tools_enabled=False))
    _switch(ws, "reminders")
    assert features_off(ws) == frozenset({"reminders"})
    offered = tools_offered(registry, _owner(ws), tools_enabled=False)
    assert "reminder_keep" not in offered and "reminder_find" not in offered
    assert "extension_state" in offered  # only the feature's tools go
    # an old per-tool switch left in chat.tools_off counts for nothing: the feature's switch decides
    _switch(ws)
    assert "reminder_keep" in tools_offered(registry, _owner(ws), tools_enabled=False, tools_off=["reminder_keep"])


def test_reminders_off_opens_no_reminders_route_and_no_page_for_anyone() -> None:
    off = frozenset({"reminders"})
    owner = AdminAccess(owner=True, keys=[], levels=admin_levels([], True, off), roles={"owner": []}, off=sorted(off))
    assert owner.levels["reminders"] == "no" and owner.levels["logs"] == "use"
    assert not rule_allows(owner, rule_for(ADMIN_RULES, "GET", "/api/reminders"), "GET")
    assert rule_allows(owner, rule_for(ADMIN_RULES, "GET", "/api/logs/stories"), "GET")


def test_a_switchable_features_tools_have_no_switch_of_their_own_and_are_on_with_it() -> None:
    views = {v.name: v for v in hiro_tool_views(["reminder_keep"])}
    assert views["extension_state"].follows == ""
    assert views["reminder_keep"].follows == "reminders" and views["reminder_keep"].on  # its own switch counts for nothing
    off = {v.name: v for v in hiro_tool_views([], frozenset({"reminders"}))}
    assert not off["reminder_keep"].on and not off["reminder_find"].on and off["extension_state"].on


def test_reminders_off_send_nothing_plan_nothing_and_switched_on_plan_again(
    ws: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fields = ReminderFields(title="Pill", prompt="Take the pill.", date=(utc_now() + timedelta(days=1)).date().isoformat(),
                            time="09:00")
    pill = store.add(ws, get_default_user_id(ws), fields, by_whom="person")
    for planned in wake_ups.of_part(ws, KEEPER):  # start with none, as after a switch-off
        wake_ups.remove(ws, KEEPER, planned.purpose)
    _switch(ws, "reminders")
    keeper = ReminderKeeper(ws)
    caplog.set_level(logging.INFO, logger="REMINDERS")
    asyncio.run(keeper.wake(due_purpose(pill.id)))
    asyncio.run(keeper.prepare())
    words = [r.getMessage() for r in caplog.records]
    assert any("a wake-up passed with nothing sent or read" in w for w in words)
    assert any("no wake-ups planned" in w for w in words)
    assert wake_ups.of_part(ws, KEEPER) == []
    _switch(ws)
    asyncio.run(keeper.features_changed(ws, {}))
    assert wake_ups.get(ws, KEEPER, due_purpose(pill.id)) is not None


def test_a_call_to_a_switched_off_features_tool_says_nothing_was_done(ws: Path) -> None:
    """Mind A review: with Reminders off, Hiro named reminder_keep from the history, was told only "not one of the
    tools" and still promised the reminder. The refusal now says the feature is off and nothing was kept."""
    from hirocli.tools.reminders import ReminderKeepTool
    from hirocli.tools.rights import acting_as, not_offered

    with acting_as(_owner(ws)):
        on = not_offered("reminder_keep", ReminderKeepTool())
        _switch(ws, "reminders")
        off = not_offered("reminder_keep", ReminderKeepTool())
        unknown = not_offered("no_such_tool", None)
    assert on.reason == "not_offered" and unknown.reason == "not_offered"
    assert off.reason == "feature_off"
    assert "switched Reminders off" in off.words and "nothing was kept" in off.words


def test_the_reminders_tools_add_their_lines_to_hiros_instructions_only_while_offered(ws: Path) -> None:
    from hirocli.runtime.agent_graph.context_assembly import tools_block
    from hirocli.runtime.agent_manager import turn_tool_lines

    registry = ToolRegistry()
    registry.register_all(all_tools())
    lines = turn_tool_lines(registry, tools_offered(registry, _owner(ws), tools_enabled=True))
    # In the approved order: keep, find, look up, the web
    assert [next(n for n in ("reminder_keep", "reminder_find", "look_up", "web_search") if n in line)
            for line in lines] == ["reminder_keep", "reminder_find", "look_up", "web_search"]
    block = tools_block(lines)
    assert block is not None and block.body.startswith("- ")
    _switch(ws, "reminders")
    off = turn_tool_lines(registry, tools_offered(registry, _owner(ws), tools_enabled=False))
    assert off and not any("reminder" in line for line in off)
    assert tools_block([]) is None


def test_the_turns_step_shows_each_tool_call_with_what_it_answered() -> None:
    from hirocli.runtime.agent_manager import _tool_rows

    rows = _tool_rows([
        {"name": "reminder_keep", "status": "completed", "args": '{"action":"add"}', "result": "Kept: #3 Tea."},
        {"name": "reminder_keep", "status": "refused", "args": "{}", "error": "The owner switched Reminders off"},
    ])
    assert rows[0] == ("reminder_keep", 'Asked: {"action":"add"}\nAnswered: Kept: #3 Tea.')
    assert rows[1][1].endswith("Answered: refused: The owner switched Reminders off")
