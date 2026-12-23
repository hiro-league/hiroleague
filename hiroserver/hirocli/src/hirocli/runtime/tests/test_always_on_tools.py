"""Hiro's tools available always: offered to Hiro even when tools are off for the turn (``chat.tools_enabled`` off, or
the per-message opt-out). Reading the apps' status is one: read-only and safe.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from hirocli.runtime.agent_graph.config import ChatGraphConfig
from hirocli.runtime.agent_graph.nodes.llm import LLMNodes
from hirocli.tools import all_tools
from hirocli.tools.registry import ToolRegistry


class BindingModel:
    """A chat model stand-in that remembers which tools each binding got."""

    def __init__(self, tools: tuple[str, ...] = ()) -> None:
        self.tools = tools

    def bind_tools(self, tools: Any, **kwargs: Any) -> "BindingModel":
        return BindingModel(tuple(t.name for t in tools))


def _nodes() -> LLMNodes:
    tools = [SimpleNamespace(name="extension_state"), SimpleNamespace(name="channel_disable")]
    config = ChatGraphConfig(model=BindingModel(), tools=tools, model_id="fake:m", system_prompt=None)
    services = SimpleNamespace(preferences=None, workspace_path=None)
    return LLMNodes(services=services, config=config)  # type: ignore[arg-type]


def test_tools_off_leaves_only_the_always_on_ones() -> None:
    """The agent manager offers the always-on tools alone when tools are off (Permissions phase 4 keeps them to the
    person's rights too: tools/tests/test_tool_rights.py); the model is bound to what is offered."""
    nodes = _nodes()
    assert nodes.bound_for(["extension_state", "channel_disable"]).tools == ("extension_state", "channel_disable")
    assert nodes.bound_for(["extension_state"]).tools == ("extension_state",)


def test_tools_off_with_none_always_on_is_the_plain_model() -> None:
    nodes = _nodes()
    assert nodes.bound_for([]) is nodes._model


def test_reading_extensions_the_reminders_and_the_skills_tools_are_hiros_always_on_tools() -> None:
    registry = ToolRegistry()
    registry.register_all(all_tools())
    assert registry.hiro_always_tool_names() == frozenset(
        {"extension_state", "reminder_keep", "reminder_find", "skill_leave", "skill_read", "look_up"})
    assert "extension_state" in {t.name for t in registry.hiro_tools()}
