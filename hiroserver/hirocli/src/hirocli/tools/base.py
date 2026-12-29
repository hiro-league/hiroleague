"""Base Tool abstraction for Hiro.

A Tool is the single unit of functionality — it owns its schema and execution
logic.  Both CLI commands and the AI agent are thin callers that invoke
tool.execute() and render/forward the result.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from .rights import ToolRight


# Whether a tool is one of Hiro's tools (``Tool.available_to_hiro``)
AvailableToHiro = Literal["never", "with_tools", "always"]


@dataclass
class ToolParam:
    """Descriptor for a single tool parameter."""

    type_: type
    description: str
    required: bool = True


@dataclass(frozen=True)
class ToolAnswer:
    """One of Hiro's tools' answer with something beside it: ``text`` is all the model reads in its turn. The tool's
    record, on the person's message, also holds what later turns read of the call in place of the answer (``later``;
    "" for its first words, as for any tool) and what the tool itself reads again another day (``kept``)."""

    text: str
    later: str = ""
    kept: dict[str, Any] = field(default_factory=dict)


class Tool(ABC):
    """Base class for all Hiro tools.

    Subclasses declare:
      - name:         unique snake_case identifier used by the agent and CLI
      - description:  human/LLM-readable summary
      - params:       flat dict of ToolParam — single source of truth for
                      both CLI argument specs and LLM tool schemas
      - execute():    the actual logic, returns a plain dataclass result
      - runtime:      class attribute; True when the tool needs a live
                      ``CommunicationManager`` (see ToolRegistry RuntimeContext).
      - surfaces:     where else this tool shows: ``cli`` and ``http`` (the default, both). Override to
                      restrict, e.g. ``frozenset({"cli"})``. Whether Hiro gets it is ``available_to_hiro``.
                      The control port runs only a tool on ``http`` (``ToolRegistry``'s
                      ``port_policy``): a ``cli``-only tool runs in the ``hiro`` command's own
                      process, never through the port.
      - writer_param: the parameter naming the person a message is written as (``message_send``'s
                      ``person_id``). Only an in-process caller sets it (the admin, as its signed-in
                      person); the control port refuses it, so a caller never writes as someone else.
      - port_refused: parameters the control port refuses when set (a purge): what deletes folders runs only in the
                      ``hiro`` command's own process, on the machine.
      - available_to_hiro: whether the tool is one of Hiro's tools, those Hiro can use in a chat:
                      ``"never"`` (the default: it never reaches the model), ``"with_tools"`` (when tools are on
                      for the turn: ``chat.tools_enabled`` on and no per-message opt-out) or ``"always"`` (with
                      tools on or off). The owner can still switch it off (``chat.tools_off``), unless it is built in.
                      The set is held by ``tools/tests/test_hiros_tools.py``'s locked map.
      - built_in:     one of Hiro's tools that is part of how Hiro works (reading and leaving a skill, looking up what
                      it knows): it has no switch, and its name in ``chat.tools_off`` counts for nothing.
      - shown_as, shown_help: one of Hiro's tools as the owner sees it in Settings (Skills and tools): its name and
                      one short line, from the person's side ("App status", "Hiro reads the live status of ...").
      - in_instructions: one line for Hiro's instructions while the turn offers the tool: when to reach for it.
                      Only for a tool Hiro can forget to use when nothing in the person's words names it (the
                      reminders: "took my pill" closes one); most tools have none, and cost nothing on a turn.
      - agent_live:   when True the result is only true at the moment it is read
                      (live state, e.g. who is home). Results from earlier turns
                      are shown to the model as out of date, so it reads again
                      instead of answering from an old read kept in the history.

      - right:        the core permission a person needs for Hiro to run it for them (``tools/rights.py``,
                      Permissions phase 4): a ``ToolRight``, or ``OWNER_ONLY``. Every agent-surfaced tool names
                      one; the CLI and the control server act as the owner and never read it. Every tool that names
                      one keeps it, one of Hiro's or not.

    Workspace-scoped tools use ``runtime = False`` (default). Tools that expose
    ``execute_async()`` are invoked via ``ToolRegistry.invoke_async`` from the
    server HTTP handler so the asyncio event loop is not deadlocked.
    """

    name: str
    description: str
    params: dict[str, ToolParam]
    # Class-level marker — instance lookup via ``type(self).runtime``
    runtime: bool = False
    # Where else this tool shows (the hiro command, the control port). Override to restrict.
    surfaces: frozenset[str] = frozenset({"cli", "http"})
    # The parameter naming whom a message is written as: in-process callers only, refused on the control port
    writer_param: str | None = None
    # Parameters the control port refuses when set (Ground B: a purge deletes folders, so only the hiro command runs it)
    port_refused: frozenset[str] = frozenset()
    # Whether Hiro can use it in a chat: never (the default), when tools are on, or always
    available_to_hiro: AvailableToHiro = "never"
    # Part of how Hiro works: the owner has no switch for it
    built_in: bool = False
    # One of Hiro's tools as the owner sees it in Settings: its name and one short line
    shown_as: str = ""
    shown_help: str = ""
    # A line for Hiro's instructions while the turn offers the tool: when to reach for it ("" for none)
    in_instructions: str = ""
    # Live result: earlier turns' results are shown to the model as out of date.
    agent_live: bool = False
    # The core permission Hiro's turn must hold to run it (None: the owner's only; the contract test refuses it)
    right: "ToolRight | None" = None

    async def turn_description(self) -> str | None:
        """What Hiro reads about this tool this turn, when it is built from live state (App status names the apps
        connected); None keeps ``description``."""
        return None

    def runs_beside(self, args: dict[str, Any]) -> bool:
        """Whether this call of Hiro's may run at the same time as others like it that the model asked for in the same
        answer. No by default: calls that change things run in the order the model gave them. A tool says yes only
        for a call that waits on something slow and whose saves are safe beside each other."""
        return False

    def attach_runtime(self, ctx: Any) -> None:
        """Inject registry runtime context — no-op unless a subclass overrides."""
        return

    @abstractmethod
    def execute(self, **kwargs: Any) -> Any: ...
