"""Base Tool abstraction for Hiro.

A Tool is the single unit of functionality — it owns its schema and execution
logic.  Both CLI commands and the AI agent are thin callers that invoke
tool.execute() and render/forward the result.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .rights import ToolRight


@dataclass
class ToolParam:
    """Descriptor for a single tool parameter."""

    type_: type
    description: str
    required: bool = True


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
      - surfaces:     which callers this tool is exposed to. Default is all
                      three: cli, agent, http. Override to restrict; e.g.
                      ``frozenset({"cli", "http"})`` blocks agent exposure entirely.
                      The control port runs only a tool on ``http`` (``ToolRegistry``'s
                      ``port_policy``): a ``cli``-only tool runs in the ``hiro`` command's own
                      process, never through the port.
      - writer_param: the parameter naming the person a message is written as (``message_send``'s
                      ``person_id``). Only an in-process caller sets it (the admin, as its signed-in
                      person); the control port refuses it, so a caller never writes as someone else.
      - agent_default: when True (default) the tool is included in the agent's
                      active tool set. Set False for tools that should remain
                      agent-surfaced but are opt-in only (dangerous / noisy ops).
      - agent_always: when True the tool is always on: offered to the agent even
                      when tools are off for a turn (``chat.tools_enabled`` off, or
                      the per-message opt-out). For Hiro's own safe, read-only
                      abilities (e.g. reading what extensions know).
      - agent_live:   when True the result is only true at the moment it is read
                      (live state, e.g. who is home). Results from earlier turns
                      are shown to the model as out of date, so it reads again
                      instead of answering from an old read kept in the history.

      - right:        the core permission a person needs for Hiro to run it for them (``tools/rights.py``,
                      Permissions phase 4): a ``ToolRight``, or ``OWNER_ONLY``. Every agent-surfaced tool names
                      one; the CLI and the control server act as the owner and never read it.

    Workspace-scoped tools use ``runtime = False`` (default). Tools that expose
    ``execute_async()`` are invoked via ``ToolRegistry.invoke_async`` from the
    server HTTP handler so the asyncio event loop is not deadlocked.
    """

    name: str
    description: str
    params: dict[str, ToolParam]
    # Class-level marker — instance lookup via ``type(self).runtime``
    runtime: bool = False
    # Surfaces where this tool is exposed. Override to restrict.
    surfaces: frozenset[str] = frozenset({"cli", "agent", "http"})
    # The parameter naming whom a message is written as: in-process callers only, refused on the control port
    writer_param: str | None = None
    # Included in the agent's active set by default. False = opt-in only.
    agent_default: bool = True
    # Offered to the agent even when tools are off for the turn (always-on tools).
    agent_always: bool = False
    # Live result: earlier turns' results are shown to the model as out of date.
    agent_live: bool = False
    # The core permission Hiro's turn must hold to run it (None: the owner's only; the contract test refuses it)
    right: "ToolRight | None" = None

    def attach_runtime(self, ctx: Any) -> None:
        """Inject registry runtime context — no-op unless a subclass overrides."""
        return

    @abstractmethod
    def execute(self, **kwargs: Any) -> Any: ...
