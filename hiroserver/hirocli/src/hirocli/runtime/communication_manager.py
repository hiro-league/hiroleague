"""CommunicationManager — wire + outbound subscriber facade.

After the agent-graph redesign this module is a tiny composition root:

  - ``InboundPipeline``      — validate · permission · route by message_type; a chat message goes to the hub.
  - ``EventHub``             — every event's one way in; this manager runs its conversation turn route.
  - ``OutboundPipeline``     — queue · permission · dispatch via OutboundSink.
  - ``GraphEventSubscriber`` — bridges agent-graph events to outbound
    envelopes + storage side effects (persist, mirror, transcribed, text
    reply, voiced, error fallback).

The old ``MessageFlow``, ``MessageAdapterPipeline``, post-adapt hooks, and
``inbound_queue`` are gone. All STT/vision/TTS work lives inside the
agent graph; outbound side effects subscribe to the graph events.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk.models import UnifiedMessage
from hiro_commons import tasks
from hiro_commons.log import Logger

from .event_hub import CONVERSATION_TURN, Event, EventHub
from .permission_gate import PermissionGate, limits_of
from .graph_event_subscriber import GraphEventSubscriber
from .inbound_pipeline import InboundPipeline
from .outbound_pipeline import OutboundPipeline
from .server_context import ServerContext

if TYPE_CHECKING:
    from .agent_manager import AgentManager
    from .event_handler import EventHandler
    from .outbound_sink import OutboundSink
    from .request_handler import RequestHandler

log = Logger.get("COMM_MAN")


class CommunicationManager:
    """Routes messages between channel plugins and the agent graph runner."""

    def __init__(
        self,
        ctx: ServerContext,
        sink: "OutboundSink",
        event_handler: "EventHandler | None" = None,
        request_handler: "RequestHandler | None" = None,
    ) -> None:
        self._ctx = ctx
        # Every event reaches Hiro through the hub and its permission gate (Hiro Row 1 - Mind A, phases 3 and 6); this
        # manager runs its conversation turn route, the one a person's message takes
        workspace = Path(ctx.workspace_path)
        self.hub = EventHub(gate=PermissionGate(workspace, limits_of(workspace)), workspace_path=workspace)
        self.hub.route(CONVERSATION_TURN, self._turn_for)
        self._outbound = OutboundPipeline(ctx=ctx, sink=sink)
        # Subscribers attach to graph events; the AgentManager forwards
        # ``custom`` stream entries to ``graph_subscriber.dispatch``.
        self.graph_subscriber = GraphEventSubscriber(
            ctx=ctx,
            emit_outbound=self.enqueue_outbound,
        )
        self._agent_manager: "AgentManager | None" = None
        self._inbound = InboundPipeline(
            ctx=ctx,
            hub=self.hub,
            emit_outbound=self.enqueue_outbound,
            request_handler=request_handler,
            event_handler=event_handler,
        )

    # ------------------------------------------------------------------
    # Wiring
    # ------------------------------------------------------------------

    def attach_agent_manager(self, agent_manager: "AgentManager") -> None:
        """Wire the agent runner. Called by the composition root after build."""
        self._agent_manager = agent_manager

    @property
    def ctx(self) -> ServerContext:
        return self._ctx

    @property
    def outbound_queue(self):
        """Backwards-compatible alias kept for tests / inspection."""
        return self._outbound.queue

    # ------------------------------------------------------------------
    # Public surface
    # ------------------------------------------------------------------

    async def receive(
        self,
        data: dict[str, Any],
        *,
        person_id: str | None = None,
    ) -> None:
        """The extension manager's chat handler (relayed chat lands here).

        A chat ``message`` is saved before this returns, so a synthetic injector's (Admin UI / CLI ``message_send``)
        follow-up HTTP refresh sees the row. ``person_id`` is the writer such an injector hands in (Permissions phase
        3): never read from the message.
        """
        await self._inbound.receive(data, person_id=person_id)

    async def enqueue_outbound(self, msg: UnifiedMessage) -> None:
        """Place a message on the outbound queue."""
        await self._outbound.enqueue(msg)

    def take_waiting(self, channel: str) -> None:
        """A channel is ready to send: its send line takes the replies that wait for it."""
        self._outbound.take_waiting(channel)

    async def serve(self) -> None:
        """Run the outbound worker. Add to ``asyncio.gather`` alongside the ExtensionManager."""
        log.info("✅ Communication Manager started")
        await self._outbound.run()

    # ------------------------------------------------------------------
    # Internal — the hub's conversation turn route, which a person's message takes.
    # ------------------------------------------------------------------

    async def _turn_for(self, event: Event) -> None:
        """The conversation turn route: today's turn for the message the event carries."""
        await self._dispatch_to_agent(event.carries["message"], inbound_pk=event.carries["inbound_pk"])

    async def _dispatch_to_agent(
        self,
        msg: UnifiedMessage,
        *,
        inbound_pk: int | None,
    ) -> None:
        """Hand a saved inbound message to the agent graph, which runs in the background. ``inbound_pk`` is its row
        (None when it could not be saved)."""
        if self._agent_manager is None:
            log.error(
                "❌ AgentManager not attached — message dropped",
                msg_id=msg.routing.id,
            )
            return

        tasks.keep(
            self._agent_manager.handle(msg, inbound_pk=inbound_pk),
            name=f"agent-{msg.routing.id}",
        )
