"""Hiro's tools (Hiro Row 1 - Ground, Tools build): the commands Hiro can use in a chat, each set on the command by one
setting, ``available_to_hiro``. Today App status (``extension_state``)
and the reminders tools (keep: add, change, done or cancel; and find: Hiro Row 1 - Mind A), each available always.

The contract: the set below is the one Michel agreed, and a command it doesn't name is never available to Hiro; the
owner's switch for a tool takes it out of every turn; App status names each app connected and approved to tell Hiro,
with the app's own line, and no other; a name that isn't one of the turn's tools is refused in words, not counted as a
failure.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hiro_channel_sdk.approvals import HIRO_TELL, PEOPLE_SEE, ApprovedItem
from langchain_core.messages import AIMessage

from hirocli.domain import approvals
from hirocli.domain.extensions import add_paired_extension
from hirocli.runtime.agent_graph.config import ChatGraphConfig
from hirocli.runtime.agent_graph.nodes.llm import LLMNodes
from hirocli.runtime.agent_manager import tools_offered, turn_descriptions
from hirocli.tools import all_tools
from hirocli.tools.extension_state import ExtensionStateTool, describe_apps, tell_line
from hirocli.tools.langchain_adapter import to_langchain
from hirocli.tools.registry import ToolRegistry
from hirocli.tools.rights import Acting

# Hiro's tools, and when each is available: the set the code and this test agree on (the design's "Hiro's tools")
HIROS_TOOLS: dict[str, str] = {
    "extension_state": "always",
    # the reminders tool (Hiro Row 1 - Mind A)
    **dict.fromkeys(["reminder_keep", "reminder_find"], "always"),
}


def _registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register_all(all_tools())
    return registry


def _owner(path: Path) -> Acting:
    return Acting(person_id="p-owner", name="Misho", user_id=1, owner=True, workspace_path=path)


# -- the set -----------------------------------------------------------------------------------------------------------


def test_the_set_of_hiros_tools_is_the_one_agreed_and_every_other_command_is_never() -> None:
    settings = {t.name: type(t).available_to_hiro for t in all_tools()}
    assert {n: v for n, v in settings.items() if v != "never"} == HIROS_TOOLS
    assert set(settings.values()) <= {"never", "with_tools", "always"}


def test_each_of_hiros_tools_names_a_permission_a_description_and_how_the_owner_sees_it() -> None:
    for t in _registry().hiro_tools():
        assert type(t).right is not None, t.name
        assert t.description.strip() and t.shown_as.strip() and t.shown_help.strip(), t.name


def test_settings_reads_hiros_tools_for_their_switches() -> None:
    from hirocli.admin_svelte.routes.preferences import hiro_tool_views

    views = {v.name: v.model_dump() for v in hiro_tool_views([])}
    # The reminders tools follow the owner's switch for the whole feature, so they have none of their own
    assert set(views) == set(HIROS_TOOLS) - {"reminder_keep", "reminder_find"}
    assert views["extension_state"] == {
        "name": "extension_state", "label": "App status",
        "help": "Hiro reads the live status of the connected apps, for example who is home.", "available": "always",
        "on": True,
    }
    assert {v.name: v.on for v in hiro_tool_views(["extension_state"])}["extension_state"] is False


def test_no_command_shows_on_an_agent_surface_any_more() -> None:
    """Whether Hiro gets a command is its one setting: ``surfaces`` names only the hiro command and the port."""
    assert all(type(t).surfaces <= {"cli", "http"} for t in all_tools())


def test_the_registry_lists_hiros_tools_in_name_order() -> None:
    registry = _registry()
    assert [t.name for t in registry.hiro_tools()] == sorted(HIROS_TOOLS)
    assert registry.hiro_always_tool_names() == frozenset(n for n, v in HIROS_TOOLS.items() if v == "always")


# -- the switches ------------------------------------------------------------------------------------------------------


_ALWAYS = sorted(n for n, v in HIROS_TOOLS.items() if v == "always")


def test_hiros_always_tools_are_in_a_turn_with_tools_on_or_off(tmp_path: Path) -> None:
    registry = _registry()
    assert tools_offered(registry, _owner(tmp_path), tools_enabled=True) == _ALWAYS
    assert tools_offered(registry, _owner(tmp_path), tools_enabled=False) == _ALWAYS


def test_a_tool_the_owner_turned_off_is_in_no_turn(tmp_path: Path) -> None:
    registry = _registry()
    for tools_enabled in (True, False):
        offered = tools_offered(registry, _owner(tmp_path), tools_enabled, ["extension_state"])
        assert offered == [n for n in _ALWAYS if n != "extension_state"]


def test_a_name_in_tools_off_that_isnt_one_of_hiros_tools_is_ignored(tmp_path: Path) -> None:
    registry = _registry()
    assert tools_offered(registry, _owner(tmp_path), True, ["log_tail", "no_such_tool"]) == _ALWAYS


def test_tools_off_is_a_setting_empty_by_default() -> None:
    from hirocli.domain.preferences.models_chat import ChatPreferences

    assert ChatPreferences().tools_off == []
    assert ChatPreferences.model_validate({"tools_off": ["extension_state"]}).tools_off == ["extension_state"]


# -- App status names the apps ---------------------------------------------------------------------------------------


def _info(name: str, line: str | None) -> dict[str, Any]:
    asks = [{"permission": PEOPLE_SEE, "why": "To know the family"}]
    if line is not None:
        asks.append({"permission": HIRO_TELL, "why": line})
    return {"name": name, "description": f"The {name} app", "asks": asks}


def _app_status(path: Path, apps: dict[str, tuple[dict[str, Any], list[ApprovedItem] | None]]) -> ExtensionStateTool:
    """App status with a running core's apps: each paired in the workspace with its approval, and connected."""
    live: dict[str, dict[str, Any]] = {}
    for name, (info, approved) in apps.items():
        app = add_paired_extension(path, name=name, public_key=f"k-{name}", info=info)
        approvals.write(path, app.extension_id, approved)
        live[app.extension_id] = {"name": name, "info": info}
    manager = SimpleNamespace(snapshot=lambda: live)
    tool = ExtensionStateTool()
    tool.attach_runtime(SimpleNamespace(comm_manager=SimpleNamespace(
        ctx=SimpleNamespace(extension_manager=manager, workspace_path=path))))
    return tool


def test_app_status_names_each_app_approved_to_tell_hiro_with_its_own_line_and_no_other(tmp_path: Path) -> None:
    tool = _app_status(tmp_path, {
        "home": (_info("home", "Lets Hiro answer who is home and where"), [ApprovedItem(permission=HIRO_TELL)]),
        "code": (_info("code", "Lets Hiro answer how the code is doing"), [ApprovedItem(permission=HIRO_TELL)]),
        "net": (_info("net", "Lets Hiro answer how the network is"), [ApprovedItem(permission=PEOPLE_SEE)]),
    })
    text = asyncio.run(tool.turn_description())
    assert text is not None
    assert "- code: Lets Hiro answer how the code is doing\n- home: Lets Hiro answer who is home and where" in text
    assert "net" not in text and "network" not in text  # not approved to tell Hiro: never named


def test_an_app_from_before_approvals_is_named_with_its_description(tmp_path: Path) -> None:
    tool = _app_status(tmp_path, {"home": ({"name": "home", "description": "The home"}, None)})
    assert "- home: The home" in (asyncio.run(tool.turn_description()) or "")


def test_with_no_app_app_status_says_so() -> None:
    assert "No app tells Hiro anything now" in describe_apps([])
    assert ExtensionStateTool().description  # the hiro command and the port read the fixed one


def test_the_same_apps_give_the_same_words_in_any_order() -> None:
    assert describe_apps([("home", "a"), ("code", "b")]) == describe_apps([("code", "b"), ("home", "a")])


def test_an_apps_line_is_its_hiro_tell_why() -> None:
    assert tell_line(_info("home", "Who is home")) == "Who is home"
    assert tell_line(_info("home", None)) == "The home app"  # no hiro.tell ask: its description


def test_a_turns_descriptions_are_built_for_its_tools_only(tmp_path: Path) -> None:
    registry = ToolRegistry()
    tool = _app_status(tmp_path, {"home": (_info("home", "Who is home"), [ApprovedItem(permission=HIRO_TELL)])})
    registry.register(tool)
    assert "- home: Who is home" in asyncio.run(turn_descriptions(registry, ["extension_state"]))["extension_state"]
    assert asyncio.run(turn_descriptions(registry, [])) == {}


# -- the model reads the turn's tools ---------------------------------------------------------------------------------


class _Model:
    def bind_tools(self, chosen: Any, **_: Any) -> Any:
        return SimpleNamespace(tools=tuple((t.name, t.description) for t in chosen))


def _nodes(tools: list[Any]) -> LLMNodes:
    config = ChatGraphConfig(model=_Model(), tools=tools, model_id="fake:m", system_prompt=None)  # type: ignore[arg-type]
    return LLMNodes(services=SimpleNamespace(preferences=None, workspace_path=None), config=config)  # type: ignore[arg-type]


def test_two_turns_under_the_same_switches_get_the_same_tools_and_schemas() -> None:
    nodes = _nodes([to_langchain(t) for t in _registry().hiro_tools()])
    first = nodes.bound_for(["extension_state"], {"extension_state": "Read: home"})
    assert nodes.bound_for(["extension_state"], {"extension_state": "Read: home"}) is first
    assert first.tools == (("extension_state", "Read: home"),)


def test_a_new_app_changes_what_the_model_reads() -> None:
    nodes = _nodes([to_langchain(t) for t in _registry().hiro_tools()])
    before = nodes.bound_for(["extension_state"], {"extension_state": "Read: home"})
    after = nodes.bound_for(["extension_state"], {"extension_state": "Read: home, code"})
    assert after is not before and after.tools == (("extension_state", "Read: home, code"),)


# -- a name that isn't one of the turn's tools -------------------------------------------------------------------------


def _call(nodes: LLMNodes, name: str, offered: list[str]) -> Any:
    state = {"messages": [AIMessage(content="", tool_calls=[{"name": name, "args": {}, "id": "c1"}])],
             "tools_offered": offered}
    return asyncio.run(nodes.tools_node(state, lambda *_: None))["messages"][0]


@pytest.mark.parametrize("name", ["log_tail", "no_such_command"])
def test_a_name_that_isnt_one_of_the_turns_tools_is_refused_in_words_with_no_problem_line(
    name: str, caplog: pytest.LogCaptureFixture
) -> None:
    """A command Hiro can't use (log_tail) and no command at all are the same: refused, never a failure."""
    nodes = _nodes([to_langchain(t) for t in _registry().hiro_tools()])
    caplog.set_level(logging.INFO, logger="AGENT.GRAPH")
    answer = _call(nodes, name, ["extension_state"])
    assert answer.content == f"Not allowed: {name} isn't one of the tools for this conversation."
    refused = [r for r in caplog.records if "Tool refused" in r.getMessage()]
    assert len(refused) == 1 and refused[0].levelno == logging.INFO
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
