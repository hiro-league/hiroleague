"""ToolRegistry — central dispatch for all Hiro tools.

The registry holds one instance of every registered Tool. Callers — HTTP POST
`/invoke`, tests — should use ``invoke_async`` from asyncio contexts so tools
that need the live inbound pipeline (e.g. ``message_send``) can ``await``.
Synchronous ``invoke()`` remains for offline callers but refuses async-only tools.

CLI commands and offline code that target workspace-scoped tools keep calling
``tool.execute()`` on imported instances directly when appropriate.

The server's registry holds every call to :func:`port_policy`, its one check point: what a call through the control
port may run, and in which workspace (the core's own). Ground B phase 11: a call runs only for a caller
(``domain/callers.py``): the control port names the owner at this machine after its token check; a registry call that
names nobody is refused (``no_caller``), whatever policy the registry has.
"""

from __future__ import annotations

import asyncio
import functools
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..domain.workspace import load_registry
from .base import Tool

if TYPE_CHECKING:
    from ..runtime.communication_manager import CommunicationManager


# Hiro's tools a turn offers before the others: taking a skill up, leaving it, then reading what isn't in front of it
_FIRST = ("skill_read", "skill_leave", "look_up")


@dataclass(frozen=True)
class RuntimeContext:
    """Live handles for tools that need an in-process ``CommunicationManager``."""

    comm_manager: CommunicationManager

    #: Server event loop — same loop that runs FastAPI and CommunicationManager helpers.
    loop: asyncio.AbstractEventLoop


class ToolNotFoundError(Exception):
    """Raised when invoke() is called with an unknown tool name."""


class ToolAsyncOnlyError(Exception):
    """Tool must be awaited via invoke_async(); sync invoke() is unsupported."""


class ToolRefusedHere(Exception):
    """A tool this caller may not run: ``words`` for the person, ``reason`` for the log (``not_on_port``,
    ``names_writer``, ``other_workspace``, ``no_caller``)."""

    def __init__(self, words: str, reason: str) -> None:
        super().__init__(words)
        self.words = words
        self.reason = reason


# Called before a registry call runs a tool: raises ToolRefusedHere to refuse it, else returns the params it runs with.
PolicyFn = Callable[[Tool, dict[str, Any]], dict[str, Any]]


@dataclass(frozen=True)
class PortWorkspace:
    """The workspace a core serves, as a call through its port may name it: its id (None: a folder the workspace list
    doesn't hold) and its name."""

    id: str | None
    name: str = ""


def port_policy(tool: Tool, params: dict[str, Any], own: PortWorkspace | None = None) -> dict[str, Any]:
    """What a call through the control port may run. The port's callers (the ``hiro`` command, the admin for another
    workspace) act as the owner, so a tool kept off ``http`` (setting the owner's password, the service) runs only in
    the ``hiro`` command's own process; and nobody writes a message as someone else (the admin names its signed-in
    person in-process). A core's port acts on its own workspace only (``own``, bound by the server): a tool's
    ``workspace`` is filled with it, and another is refused. Returns the params the tool runs with."""
    if "http" not in type(tool).surfaces:
        raise ToolRefusedHere(
            f"{tool.name} can't be run through Hiro's control port: run its `hiro` command on this machine.",
            "not_on_port",
        )
    refused = sorted(p for p in type(tool).port_refused if params.get(p))
    if refused:
        raise ToolRefusedHere(
            f"{tool.name} with {', '.join(refused)} deletes folders, so it isn't run through Hiro's control port: "
            "run its `hiro` command on this machine.",
            "not_on_port",
        )
    writer = type(tool).writer_param
    if writer and params.get(writer):
        raise ToolRefusedHere(
            f"{tool.name} through Hiro's control port is written as the owner: it can't name another writer.",
            "names_writer",
        )
    if own is not None and "workspace" in tool.params:
        params = {**params, "workspace": _own_workspace(tool, params.get("workspace"), own)}
    return params


def port_policy_for(workspace_id: str | None) -> PolicyFn:
    """The server's check point: ``port_policy`` bound to the core's own workspace, by its id in the workspace list."""
    entry = load_registry().workspaces.get(workspace_id or "")
    return functools.partial(port_policy, own=PortWorkspace(workspace_id, entry.name if entry else ""))


def _own_workspace(tool: Tool, asked: Any, own: PortWorkspace) -> str:
    """The workspace a call through this core's port runs in: always the core's own. A fix (Ground B): a tool given
    none, or another, acted on the registry's default or that other workspace, whose own core never saw it."""
    if own.id is None:
        raise ToolRefusedHere(
            f"{tool.name} can't be run through this core's control port: its folder isn't in the workspace list. "
            "Run its `hiro` command with the core stopped.",
            "other_workspace",
        )
    if asked in (None, "", own.id) or (own.name and asked == own.name):
        return own.id
    raise ToolRefusedHere(
        f"{tool.name} through this core's control port acts on its own workspace ({own.name or own.id}), not on "
        f"'{asked}': run the command for that workspace's own core.",
        "other_workspace",
    )


def _named_caller(tool: Tool) -> None:
    """A registry call runs only for a caller: a fix (Ground B phase 11), a registry with no policy ran anything for
    anyone."""
    from ..domain.callers import current

    if current() is None:
        raise ToolRefusedHere(f"{tool.name} was refused: the call names nobody.", "no_caller")


class ToolExecutionError(Exception):
    """Wraps an unexpected exception raised inside tool.execute()."""

    def __init__(self, tool_name: str, cause: Exception) -> None:
        super().__init__(f"Tool '{tool_name}' raised: {cause}")
        self.tool_name = tool_name
        self.cause = cause


@dataclass
class InvokeResult:
    """Structured return value from registry invoke methods."""

    tool_name: str
    result: Any


class ToolRegistry:
    """Holds tool instances and dispatches invoke() / invoke_async() calls."""

    def __init__(
        self,
        policy: PolicyFn | None = None,
        runtime: RuntimeContext | None = None,
    ) -> None:
        self._tools: dict[str, Tool] = {}
        self._policy = policy
        self._runtime = runtime

    def register(self, tool: Tool) -> None:
        """Add a tool instance and attach runtime context when applicable."""
        self._tools[tool.name] = tool
        if self._runtime is not None and type(tool).runtime:
            tool.attach_runtime(self._runtime)

    def register_all(self, tools: list[Tool]) -> None:
        """Add multiple tool instances to the registry."""
        for tool in tools:
            self.register(tool)

    def get(self, tool_name: str) -> Tool:
        """The registered instance (its runtime attached), for an in-process caller that runs it itself."""
        if tool_name not in self._tools:
            raise ToolNotFoundError(f"Unknown tool: '{tool_name}'.")
        return self._tools[tool_name]

    def names(self) -> list[str]:
        """Return all registered tool names."""
        return list(self._tools.keys())

    def tool_instances(self, *, surface: str | None = None) -> list[Tool]:
        """Return registered tools in deterministic name order (for stable agent binding).

        When *surface* is given, only tools whose ``surfaces`` class attribute
        contains that string are returned (e.g. ``surface="http"``).
        """
        items = [self._tools[k] for k in sorted(self._tools.keys())]
        if surface is None:
            return items
        return [t for t in items if surface in type(t).surfaces]

    def hiro_tools(self) -> list[Tool]:
        """Hiro's tools, the ones available to Hiro, when tools are on or always: the skills' three first, as every
        turn offers them, then the others in name order. The order a turn offers its tools in, the same every time."""
        mine = [t for t in self.tool_instances() if type(t).available_to_hiro != "never"]
        return sorted(mine, key=lambda t: _FIRST.index(t.name) if t.name in _FIRST else len(_FIRST))

    def hiro_always_tool_names(self) -> frozenset[str]:
        """Names of Hiro's tools available always: a turn gets them with tools off too."""
        return frozenset(t.name for t in self.hiro_tools() if type(t).available_to_hiro == "always")

    def hiro_live_tool_names(self) -> frozenset[str]:
        """Names of Hiro's tools whose results are live: older reads are shown as out of date."""
        return frozenset(t.name for t in self.hiro_tools() if type(t).agent_live)

    def schema(self) -> list[dict[str, Any]]:
        """Return a JSON-serialisable schema for all registered tools."""
        result = []
        for tool in self._tools.values():
            result.append({
                "name": tool.name,
                "description": tool.description,
                "params": {
                    name: {
                        "type": param.type_.__name__,
                        "description": param.description,
                        "required": param.required,
                    }
                    for name, param in tool.params.items()
                },
            })
        return result

    def invoke(self, tool_name: str, params: dict[str, Any] | None = None) -> InvokeResult:
        """Synchronous dispatch. Async-only tools raise ``ToolAsyncOnlyError``."""
        if tool_name not in self._tools:
            raise ToolNotFoundError(f"Unknown tool: '{tool_name}'. Available: {self.names()}")

        tool = self._tools[tool_name]
        params = params or {}
        _named_caller(tool)
        if self._policy is not None:
            params = self._policy(tool, params)
        safe_params = {k: v for k, v in params.items() if k in tool.params}

        if callable(getattr(tool, "execute_async", None)):
            raise ToolAsyncOnlyError(
                f"Tool '{tool_name}' is async-only — use invoke_async()."
            )

        try:
            result = tool.execute(**safe_params)
        except Exception as exc:
            raise ToolExecutionError(tool_name, exc) from exc

        return InvokeResult(tool_name=tool_name, result=result)

    async def invoke_async(self, tool_name: str, params: dict[str, Any] | None = None) -> InvokeResult:
        """Async dispatch — ``execute_async()`` when defined, else executor-backed ``execute()``."""
        if tool_name not in self._tools:
            raise ToolNotFoundError(f"Unknown tool: '{tool_name}'. Available: {self.names()}")

        tool = self._tools[tool_name]
        params = params or {}
        _named_caller(tool)
        if self._policy is not None:
            params = self._policy(tool, params)
        safe_params = {k: v for k, v in params.items() if k in tool.params}

        exec_async = getattr(tool, "execute_async", None)
        try:
            if callable(exec_async):
                result = await exec_async(**safe_params)
            else:
                result = await asyncio.to_thread(tool.execute, **safe_params)
        except Exception as exc:
            raise ToolExecutionError(tool_name, exc) from exc

        return InvokeResult(tool_name=tool_name, result=result)
