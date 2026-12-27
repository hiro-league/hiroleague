"""AgentManager — graph runner + event bridge.

Replaces the prior queue-draining worker. Now:

  - ``serve()`` opens the LangGraph checkpointer, builds the ``ChatAgentGraph``
    instance once per workspace, and waits on ``ctx.stop_event``.
  - ``handle(msg)`` is invoked per inbound message by ``InboundPipeline``.
    It resolves the chat channel + character, builds the initial graph state,
    streams the graph via ``astream(stream_mode=["updates", "custom"])``,
    and forwards every custom domain event to the
    ``GraphEventSubscriber`` owned by ``CommunicationManager``.

The graph (LangGraph) owns reasoning, tools, STT, vision and TTS as nodes.
Outbound side effects (persistence, mirror, transcript event, text reply,
voiced event, error fallback) live as graph-event subscribers on the comm
side — see ``graph_event_subscriber.py``.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import inspect
import time
import uuid
from collections import OrderedDict
from collections.abc import Hashable, Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk.log_scope_fields import (
    unified_message_log_scope,
)
from hiro_channel_sdk import message_story
from hiro_commons.logging_foundation import story, words
from hiro_channel_sdk.models import UnifiedMessage
from hiro_commons import tasks
from hiro_commons.one_at_a_time import OneAtATime
from hiro_commons.log import Logger, log_scope
from hiro_commons.timestamps import utc_now

from ..domain.events import DomainEvent, DomainEventType, get_domain_event_bus
from .agent_graph import (
    GRAPH_EMOJI_ONLY,
    GRAPH_ERROR,
    GRAPH_REPLY_COMPLETED,
    GRAPH_RUN_COMPLETED,
    GRAPH_RUN_FAILED,
    AgentServices,
    ChatAgentGraph,
    ChatGraphConfig,
)
from hiro_memory.ledger import RunAccumulator
from .reply_way import reply_goes
from .chat_writer import PERSON_ID_METADATA_KEY, PERSON_NAME_METADATA_KEY, PERSON_OWNER_METADATA_KEY
from .running_work import CHAT_TURN, CORE
from ..domain.message_store import FAILED, patch_message_metadata
from .agent_graph import chat_history, history_repair
from .agent_graph.felt import FeltReplies
from ..tools.rights import Acting, ToolRight, acting_for, may_use
from .agent_graph.after_turn import after_turn, hand_on
from .agent_graph.turn_scope import TurnScope
from .missed_messages import MissedMessages, age_s
from ..services.ai_ask.usage import JobLimits
from ..services.ai_ask import backups
from ..services.ai_ask.gate import GateLimitReached
from ..tools import rights
from hiro_memory.tracing import langsmith_run_id
from . import never_ran, stories
from .comm_log import (
    LOG_IN,
    comm_extras,
    comm_kind,
    comm_peer_label,
    routing_tools_enabled,
    routing_uses_knowledge,
)

if TYPE_CHECKING:
    from langgraph.graph.state import CompiledStateGraph

    from ..domain.memory import MemoryService
    from ..services.initiation.turn import Answer, Ask
    from ..tools.registry import ToolRegistry
    from .communication_manager import CommunicationManager
    from .server_context import ServerContext

log = Logger.get("AGENT")


# The graph's steps in one turn besides its rounds of tools (two steps each): intake, recall, context, the reply,
# voice and memory, with room to spare. An explicit backstop under LangGraph's own (about 10,000): the cap on tool
# rounds (chat.max_tool_rounds) is what ends a looping turn; this ends a graph that loops some other way.
_TURN_STEPS_BESIDES_TOOLS = 30

# What the person reads when a turn is stopped at its time limit (chat.turn_time_limit_s).
TIME_LIMIT_WORDS = "This took longer than I'm allowed for one answer, so I stopped. Please try again, or ask for less at once."

# Once the reply is out, the work left in the turn (the voice reply) has this share of the turn's limit; past it the
# voice is dropped, the turn ends completed, and the conversation's next message no longer waits (Ground B).
AFTER_REPLY_SHARE = 0.5
# How long a stop waits for memory's saves in progress (a window's AI extraction takes tens of seconds); a save still
# running then is cut, and its window is saved again after the start.
MEMORY_STOP_WAIT_S = 30.0
# A reply that goes out past this share of the turn's limit was slow: a warning, so it shows in the problems.
SLOW_REPLY_SHARE = 0.75


def limit_words(why: str) -> str:
    """What the person reads when the AI limits stop a turn (at its start or in a round of its reply)."""
    return f"I can't answer right now: my AI limit is used ({why})."


# Keep the public helpers the old test surface imports.
__all__ = [
    "AgentManager",
    "_audio_extension_for_media_type",
    "_reply_content_type",
]


def _reply_content_type(content: Any) -> str:
    if isinstance(content, list):
        return f"list[{len(content)}]"
    return type(content).__name__


def _conversation_of(msg: UnifiedMessage) -> Hashable:
    """The conversation a message's turn belongs to (the inbound check stamped it), the key of its line."""
    from ..domain.conversation_channel import CHAT_CHANNEL_ID_METADATA_KEY, parse_chat_channel_id

    try:
        return parse_chat_channel_id((msg.routing.metadata or {}).get(CHAT_CHANNEL_ID_METADATA_KEY))
    except ValueError:
        return f"{msg.routing.channel}:{msg.routing.sender_id}"


def _close_run(accumulator: RunAccumulator, run_id: str, run_row: dict[str, str]) -> None:
    """Write the turn's run row and let its ledger place go."""
    accumulator.sink.write_run_row(accumulator, **run_row)
    accumulator.sink.evict_run(run_id)


async def _close_run_after(pending: list[asyncio.Task[Any]], accumulator: RunAccumulator, run_id: str,
                           run_row: dict[str, str]) -> None:
    """Close the turn's run record once the work it left (its memory step, its reaction) has ended, however it ended."""
    await asyncio.gather(*pending, return_exceptions=True)  # each one's failure is logged by tasks.keep
    _close_run(accumulator, run_id, run_row)


async def _turn_ai_after(pending: list[asyncio.Task[Any]], recorded: asyncio.Task[Any], workspace_path: Path,
                         sending_id: str, accumulator: RunAccumulator) -> None:
    """The turn's AI totals on its Events step, written again once the work it left (its memory step, its reaction)
    has ended: the step is kept when the reply goes out, before that step's calls are counted."""
    from ..domain import mind_records

    await asyncio.gather(recorded, *pending, return_exceptions=True)  # each one's failure is logged by tasks.keep
    await asyncio.to_thread(mind_records.safely, "a conversation turn's AI calls", mind_records.set_step_ai,
                            workspace_path, sending_id, mind_records.TURN, _turn_ai(accumulator))


# How a turn ended, as the Events page says it
_TURN_ENDED = {"completed": "Hiro replied", "cancelled": "The turn was cancelled"}


def _turn_ai(accumulator: RunAccumulator | None) -> dict[str, Any] | None:
    """The turn's AI calls as its run record adds them up (the model, the tokens, the cost); None with no record."""
    if accumulator is None or not (accumulator.model or accumulator.input_tokens or accumulator.output_tokens):
        return None
    return {"model": accumulator.model, "tokens_in": accumulator.input_tokens,
            "tokens_out": accumulator.output_tokens, "cost": round(accumulator.cost_usd, 6)}


def _tool_rows(tools: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """One row per tool call of the turn, for the Events page: the tool's name, then what Hiro asked and what the
    tool answered (Michel, Mind A review: the reminder system's answers were hidden from the page)."""
    rows: list[tuple[str, str]] = []
    for t in tools:
        status = str(t.get("status") or "completed")
        answer = str(t.get("result") or "") if status == "completed" else f"{status}: {t.get('error') or ''}"
        rows.append((str(t.get("name") or "tool"), f"Asked: {t.get('args') or '{}'}\nAnswered: {answer}"))
    return rows


def _record_turn(workspace_path: Path, sending_id: str, at: datetime, ms: int, status: str, detail: str, said: str,
                 reply: str, ai: dict[str, Any] | None, tools: list[dict[str, Any]] | None = None) -> None:
    """Keep the turn's step on its message's event, its tool calls and how it ended (blocking; a failed write is one
    warning)."""
    from ..domain import mind_records

    if status == "failed":
        ended = "The turn stopped at its time limit" if detail == "time_limit" else f"The turn failed: {detail}"
    else:
        ended = _TURN_ENDED.get(status, status)
    step = mind_records.step(mind_records.TURN, at, ms, [("Message", said)],
                             [*_tool_rows(tools or []), ("Reply", reply), ("How it ended", ended)], ai)
    mind_records.safely("a conversation turn", mind_records.add_step, workspace_path, sending_id, step,
                        outcome=ended)


def _message_input_preview(msg: UnifiedMessage) -> str:
    texts: list[str] = []
    for item in msg.content or []:
        content_type = str(getattr(item, "content_type", "") or "")
        if content_type == "text":
            texts.append(str(getattr(item, "body", "") or ""))
    return _preview(" ".join(texts))


def _update_text_preview(chunk: Any, field: str) -> str:
    if not isinstance(chunk, dict):
        return ""
    for value in chunk.values():
        if isinstance(value, dict) and value.get(field):
            return _preview(str(value.get(field) or ""))
    return ""


_TURN_COPY = "turn-"


def turn_copy_id(message_id: str) -> str:
    """The id of Hiro's copy of one turn: the turn's own, by its message (Ground B, phase 8)."""
    return f"{_TURN_COPY}{message_id}"


def message_of_turn_copy(thread_id: str) -> str:
    """The message a turn's copy belongs to; "" for a copy of a whole conversation (before phase 8)."""
    return thread_id[len(_TURN_COPY):] if thread_id.startswith(_TURN_COPY) else ""


# What Hiro answers a person with: his words, or an emoji alone
_ANSWERS = frozenset({GRAPH_REPLY_COMPLETED, GRAPH_EMOJI_ONLY})


def _reply_is_out(event_name: str, payload: dict[str, Any]) -> bool:
    """Whether this graph event means the person has their reply (or the canned words for an empty one): the turn's
    time limit stops counting there, since the memory step after the reply runs on for minutes."""
    if event_name in _ANSWERS:
        return True
    return event_name == GRAPH_ERROR and payload.get("node") == "memory_out"




def _preview(value: str) -> str:
    return " ".join(str(value or "").split())[:280]


def _error_slug(exc: BaseException) -> str:
    name = exc.__class__.__name__.replace("Error", "").replace("Exception", "")
    return (
        "".join(ch for ch in name.lower() if ch.isalnum() or ch in {"_", "-", "."})[:80]
        or "error"
    )


def _audio_extension_for_media_type(media_type: str) -> str:
    """Re-export so tests that imported from agent_manager keep working."""
    from ..domain.media_store import audio_extension_for_media_type

    return audio_extension_for_media_type(media_type)


def _skill_by_id(workspace_path: Path, skill_id: str) -> Any:
    """The skill an id names (blocking: the skills are files); None when it is gone."""
    from ..services.skills import registry

    return next((s for s in registry.for_hiro(workspace_path) if s.id == skill_id), None)


# Hiro's per-turn knowledge recall shows the knowledge base: it needs Knowledge: see (Permissions phase 4)
KNOWLEDGE_SEE = ToolRight("knowledge", "see")


def acting_for_turn(workspace_path: Path, routing_metadata: dict[str, Any], user_id: int) -> Acting:
    """The person a turn acts for (Permissions phase 4): the writer the inbound check stamped on it, with their roles.
    Hiro's tools, its asks and its knowledge recall are held to their rights."""
    return acting_for(
        workspace_path,
        person_id=str(routing_metadata.get(PERSON_ID_METADATA_KEY) or ""),
        name=str(routing_metadata.get(PERSON_NAME_METADATA_KEY) or ""),
        user_id=user_id,
        owner=bool(routing_metadata.get(PERSON_OWNER_METADATA_KEY)),
    )


def tools_offered(
    registry: "ToolRegistry | None", acting: Acting, tools_enabled: bool, tools_off: Iterable[str] = ()
) -> list[str]:
    """The tools a turn offers the model, in the registry's order: Hiro's tools (with tools off for the turn, those available
    always), less the ones the owner switched off (``chat.tools_off``; a name that isn't one of Hiro's, or is built in, is
    ignored),
    kept to those its person may use."""
    if registry is None:
        return []
    from ..domain.features import FEATURES

    off = frozenset(tools_off)
    return [
        t.name for t in registry.hiro_tools()
        # a tool of a feature the owner switches as a whole has no switch of its own: the feature's counts (may_use)
        if (t.name not in off or type(t).built_in or _follows_a_feature(t, FEATURES))
        and (tools_enabled or type(t).available_to_hiro == "always")
        and may_use(acting, t)
    ]


def _follows_a_feature(tool: Any, features: dict[str, Any]) -> bool:
    right = type(tool).right
    spec = features.get(right.feature) if right is not None else None
    return spec is not None and spec.owner_switch


# The tools whose lines come first in Hiro's instructions, in the order Michel approved; then the others, as offered
_LINES_FIRST = ("reminder_keep", "reminder_find", "look_up")


def turn_tool_lines(registry: "ToolRegistry | None", offered: list[str]) -> list[str]:
    """The lines the turn's offered tools add to Hiro's instructions (``Tool.in_instructions``), in their approved
    order (:data:`_LINES_FIRST`)."""
    if registry is None:
        return []
    ordered = sorted(offered, key=lambda n: _LINES_FIRST.index(n) if n in _LINES_FIRST else len(_LINES_FIRST))
    return [line for name in ordered if (line := type(registry.get(name)).in_instructions)]


async def turn_descriptions(
    registry: "ToolRegistry | None", offered: list[str], acting: "rights.Acting | None" = None
) -> dict[str, str]:
    """The descriptions built from live state for this turn's tools (App status names the apps connected), by name;
    a tool that has none keeps its own. Built as ``acting``, the turn's person (App status names only the apps they
    may use)."""
    if registry is None:
        return {}
    out: dict[str, str] = {}
    token = rights.begin(acting) if acting is not None else None
    try:
        for name in offered:
            text = await registry.get(name).turn_description()
            if text is not None:
                out[name] = text
    finally:
        if token is not None:
            rights.end(token)
    return out


class AgentManager:
    """Owns the agent graph instance and dispatches per-message graph runs."""

    def __init__(
        self,
        ctx: "ServerContext",
        comm_manager: "CommunicationManager",
        *,
        tool_registry: "ToolRegistry | None" = None,
    ) -> None:
        self._ctx = ctx
        self._comm = comm_manager
        self._tool_registry = tool_registry
        # Lazily built from full ToolRegistry via langchain_adapter on first compile.
        self._lc_agent_tools: list[Any] | None = None
        self._stt = None  # built in serve()
        self._vision = None
        self._memory: "MemoryService | None" = None
        # A conversation's memory save as a job (Ground B phase 10): the runner calls it, over this manager's memory
        from ..services.memory.memory_saves import MemorySaves

        self.memory_saves = MemorySaves(ctx.workspace_path, lambda: self._memory, self._current_preferences)
        # Memory extraction as a job (Hiro Row 1 - Mind B): it needs the preferences, not the memory graph
        from ..services.memory.extraction_jobs import MemoryExtractions

        self.memory_extractions = MemoryExtractions(ctx.workspace_path, self._current_preferences)
        # Memories a settings change replaced, closing once their saves end (a stop closes them too)
        self._retiring: set[Any] = set()
        # Set once serve has stopped, its memory saves included (the server waits for it before cancelling parts)
        self._stopped = asyncio.Event()
        self._credentials = None
        self._checkpointer = None
        self._graph: ChatAgentGraph | None = None
        # Compiled-graph cache keyed by (system_prompt_hash, model fingerprint).
        self._compiled_cache: OrderedDict[tuple[Any, ...], "CompiledStateGraph"] = OrderedDict()
        self._compiled_cache_max = 24
        # Serialize PROVIDERS_CHANGED handling — burst admin writes were racing
        # cache clears and service swaps.
        self._providers_change_lock = asyncio.Lock()
        # Set once the graph is built: a message that arrives while the core starts waits for it (within its window)
        self._ready = asyncio.Event()
        # One turn at a time per conversation (handle), Hiro's own sends into a conversation too (add_sent_message)
        self._turns = OneAtATime()
        # Messages not answered in time, and their notice; the start's sweep looks at what came before this start
        self.missed = MissedMessages(ctx, comm_manager.enqueue_outbound)
        self._started_at = utc_now()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def serve(self) -> None:
        """Open the checkpointer + media services, build the graph, then wait.

        The async context for the SQLite checkpointer must stay open for the
        lifetime of the server, so ``serve`` keeps it open until
        ``ctx.stop_event`` fires. Per-message work is dispatched from
        ``InboundPipeline`` via :meth:`handle`. However it ends, it is marked
        stopped (``wait_stopped``) once its memory has closed.
        """
        try:
            await self._serve()
        finally:
            self._stopped.set()

    async def _serve(self) -> None:
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        from ..domain.credential_store import CredentialStore
        from ..domain.db import db_path
        from ..domain.workspace import workspace_id_for_path
        from ..services.memory import create_memory_service
        from ..services.stt import create_stt_service
        from ..services.vision_service import VisionService

        wid = workspace_id_for_path(self._ctx.workspace_path)
        self._credentials = (
            CredentialStore(self._ctx.workspace_path, wid) if wid is not None else None
        )

        # Build the media services here (formerly in create_adapter_pipeline).
        log.info("🕒 Loading STT service")
        self._stt = create_stt_service(
            self._ctx.workspace_path,
            prefs=self._current_preferences(),
        )
        log.info("🕒 Loading Vision service")
        self._vision = VisionService(workspace_path=self._ctx.workspace_path)
        log.info("Loading Memory service")
        self._memory = create_memory_service(
            self._ctx.workspace_path,
            prefs=self._current_preferences(),
            credential_store=self._credentials,
        )
        self._ctx.memory_service = self._memory

        self._log_agent_config()

        db = str(db_path(self._ctx.workspace_path))
        async with AsyncSqliteSaver.from_conn_string(db) as checkpointer:
            self._checkpointer = checkpointer
            await self._remove_past_copies(checkpointer)
            from ..services.memory.models import MemoryRetrievalModelCache
            from hirocli.runtime.agent_graph.workspace_ledger import workspace_ledger_sink

            services = AgentServices(
                workspace_path=self._ctx.workspace_path,
                ledger_sink=workspace_ledger_sink(self._ctx.workspace_path),
                stt=self._stt,
                vision=self._vision,
                memory=self._memory,
                credentials=self._credentials,
                checkpointer=checkpointer,
                preferences=self._ctx.preferences,
                knowledge_subgraph=self._build_knowledge_subgraph(),
                # C2: cache the recall model across turns (rebuilt only when its spec changes).
                memory_retrieval_models=MemoryRetrievalModelCache(),
            )
            self._graph = ChatAgentGraph(services)
            # Hot-reload STT when Hiro listens with another transcription profile, or that one changes. Nodes read ``self._stt`` per call,
            # so swapping the attribute is enough (compiled graphs are for chat LLM only). Voice
            # replies (Phase 7b step 5) resolve their voice profile per turn: they only need a home server's memory
            # freed when they stop using it.
            for prefix in ("voice", "media.output"):
                self._ctx.preference_reactor.on_change(prefix, self._free_unused_voices, key=f"agent.voices.{prefix}")
            self._ctx.preference_reactor.on_change(
                "llm.listen_profile",
                self._reload_stt_on_change,
                key="agent.stt",
            )
            self._ctx.preference_reactor.on_change(
                "listen.profiles",
                self._reload_stt_on_change,
                key="agent.listen-profiles",
            )
            self._ctx.preference_reactor.on_change(
                "memory",
                self._reload_memory_on_change,
                key="agent.memory",
            )
            # Phase 7b step 5 (tuning profiles -> AI profiles): the chat job's profile pick, and edits
            # to the AI profiles themselves (an edited profile must take effect like a tuning edit did).
            self._ctx.preference_reactor.on_change(
                "llm.chat_profile",
                self._evict_compiled_cache_on_llm_tuning_change,
                key="agent.chat-cache",
            )
            self._ctx.preference_reactor.on_change(
                "ai.profiles",
                self._reload_ai_profiles_on_change,
                key="agent.ai-profiles",
            )
            # The default profile: the background jobs with no profile of their own run on it, memory's and the
            # knowledge subgraph's built once, so they are rebuilt with it.
            self._ctx.preference_reactor.on_change(
                "llm.background_profile",
                self._reload_background_profile_on_change,
                key="agent.background-profile",
            )
            # Knowledge retrieval (hybrid/rewrite-model/top_k…) is read by the subgraph nodes;
            # rebuild the compiled subgraph and drop chat graphs so the new shape/settings apply.
            self._ctx.preference_reactor.on_change(
                "knowledge",
                self._reload_knowledge_on_change,
                key="agent.knowledge",
            )
            # The Graphiti graph engine (top-level ``graph.*``) is SHARED by knowledge
            # retrieval and agent memory (mem0 → Graphiti). It used to live under
            # ``knowledge.graph`` (caught by the knowledge reactor above); now that it's a
            # top-level section, rebuild BOTH consumers when it changes, or an engine edit
            # (extraction model / embedder / search recipe…) would silently not take effect.
            self._ctx.preference_reactor.on_change(
                "graph",
                self._reload_knowledge_on_change,
                key="agent.graph-knowledge",
            )
            self._ctx.preference_reactor.on_change(
                "graph",
                self._reload_memory_on_change,
                key="agent.graph-memory",
            )
            # Providers/admin mutations write the credentials index via another
            # ``CredentialStore`` instance — keep graph caches and media services in sync.
            bus = get_domain_event_bus()
            bus.subscribe(DomainEventType.PROVIDERS_CHANGED, self._handle_providers_changed)
            log.info(
                "✅ AgentManager started — workspace · graph runner ready",
                db=db,
            )
            self._ready.set()
            # What the last stop left unanswered is reported once Hiro is ready, as the channels are up by then
            tasks.keep(self.missed.sweep(self._started_at), name="missed-messages-sweep")
            try:
                await self._ctx.stop_event.wait()
            finally:
                self._ready.clear()
                bus.unsubscribe(DomainEventType.PROVIDERS_CHANGED, self._handle_providers_changed)
                self._compiled_cache.clear()
                self._graph = None
                self._checkpointer = None
                await self._close_memories_at_stop()

    # ------------------------------------------------------------------
    # Per-message entry point
    # ------------------------------------------------------------------

    async def handle(
        self,
        msg: UnifiedMessage,
        *,
        inbound_pk: int | None = None,
    ) -> None:
        """Run the graph for a single inbound message, already saved as the row ``inbound_pk`` (None when its save
        failed: the turn still answers). A message too old to answer, or one Hiro was not ready for within its window,
        is marked missed instead, and its conversation is told.

        A conversation answers one message at a time, in the order they came: two turns at once each saved Hiro's
        history, and the last to finish dropped the other's message and answer (the architecture review of December
        1, 2026). Messages arrive in order per channel (the extension manager reads a channel's frames one by one), and
        each takes its place in its conversation's line before its first wait."""
        key = _conversation_of(msg)
        if self._turns.busy(key):
            log.info(
                f"⏳ Message waits for the answer before it — {comm_peer_label(msg, self._ctx)}",
                msg_id=msg.routing.id,
            )
        async with self._turns.hold(key):
            await self._handle_in_turn(msg, inbound_pk)

    async def _handle_in_turn(self, msg: UnifiedMessage, inbound_pk: int | None) -> None:
        if self._ctx.running_work.stopping:
            # Ground B, phase 12: a stop waits for the turns running, and starts none: the message is told missed
            # (its conversation hears it at the next start), as one the core was down for
            log.info(f"⏹️ The core is stopping — the message isn't answered · {comm_peer_label(msg, self._ctx)}",
                     msg_id=msg.routing.id)
            await self.missed.miss(msg, inbound_pk)
            return
        if not await self._answerable(msg):
            await self.missed.miss(msg, inbound_pk)
            return
        if self._graph is None:
            # Ground B, phase 6: it was dropped with a warning, after the tick said Hiro answers it
            log.warning("⚠️ Graph not ready — the person is told their message wasn't answered", msg_id=msg.routing.id)
            await never_ran.answer(self._ctx, self._comm.enqueue_outbound, msg, inbound_pk, never_ran.NOT_READY)
            return

        # Re-open log scope: this runs in a task spawned by InboundPipeline.
        (
            _dev, _mid, _meth, _pv, _tc, _tsc,
        ) = unified_message_log_scope(msg, direction="inbound")
        with log_scope(
            device_id=_dev, msg_id=_mid, method=_meth,
            text_preview=_pv, traffic_class=_tc, traffic_subclass=_tsc,
        ):
            try:
                # The agent's run is a timed step of the message's story, under the server's receive; its graph run
                # (the ledger's chat-<message id>) carries the same story id.
                with message_story.hop("agent.run", msg.routing.metadata, _mid or msg.routing.id, area="AGENT",
                                       run_id=f"chat-{msg.routing.id}"):
                    # The logging plan's phase 6a: the turn is a named story (a conversation), titled with its person
                    # (Permissions phase 3: the inbound check wrote the writer on the message)
                    who = str(msg.routing.metadata.get(PERSON_NAME_METADATA_KEY) or "") or comm_peer_label(msg, self._ctx)
                    # Ground B, phase 4: unless the owner keeps the words in the logs, the title holds none; the
                    # story names its message, and the Stories page reads its words from the chat
                    if words.kept():
                        story.named(stories.CHAT_TURN.name,
                                    title=f'{who}: "{_pv}"' if _pv else f"{who} · {comm_kind(msg)}")
                    else:
                        story.named(stories.CHAT_TURN.name, title=f"{who} · {comm_kind(msg)}",
                                    **{"story.message": msg.routing.id})
                    # Running now: a stop waits for the answer (Ground B, phase 12)
                    with self._ctx.running_work.track(CORE, CHAT_TURN, "Hiro's answer", name=who):
                        await self._handle_inner(msg, inbound_pk=inbound_pk)
            except Exception as exc:
                log.error(
                    f"❌ graph run failed — {comm_peer_label(msg, self._ctx)} · {comm_kind(msg)}",
                    error=str(exc),
                    **comm_extras(msg),
                    exc_info=True,
                )
                # Ground B, phase 6: a failure before any reply was only logged; the person heard nothing
                await never_ran.answer(self._ctx, self._comm.enqueue_outbound, msg, inbound_pk, never_ran.TURN_FAILED)

    async def _turn_never_ran(self, inbound_pk: int | None, code: str, words: str) -> None:
        """A turn that ended before its graph ran (the person got a short reply saying why): its row says so, or the
        next start would report the message as missed."""
        if inbound_pk is None:
            return
        await patch_message_metadata(self._ctx.workspace_path, inbound_pk, {
            "agent": {"status": FAILED, "current_step": None, "error": {"code": code, "message": words}},
        })

    async def _answerable(self, msg: UnifiedMessage) -> bool:
        """Whether the message is still young enough to answer (``chat.answer_window_min``), waiting for Hiro while
        the core starts: at most until the message leaves its window."""
        left = int(self._current_preferences().chat.answer_window_min) * 60 - age_s(msg)
        if left <= 0:
            return False
        if self._ready.is_set():
            return True
        log.info(
            f"⏳ Hiro is starting — the message waits for it · {comm_peer_label(msg, self._ctx)}",
            msg_id=msg.routing.id,
            wait_up_to_s=round(left),
        )
        try:
            await asyncio.wait_for(self._ready.wait(), timeout=left)
        except TimeoutError:
            return False
        return True

    async def _handle_inner(
        self,
        msg: UnifiedMessage,
        *,
        inbound_pk: int | None,
    ) -> None:
        from ..domain.character import effective_character_system_prompt
        from ..domain.preferences import (
            resolve_character_llm,
            resolve_stt_model,
        )

        peer = comm_peer_label(msg, self._ctx)
        # The conversation and its character are database and file reads: off the loop (Ground B)
        thread_id, channel_id, character_id, data_user_id = await asyncio.to_thread(self._resolve_thread_character, msg)
        prefs = self._current_preferences()
        voice_input_allowed = bool(
            prefs.media.input.voice
            and resolve_stt_model(
                prefs,
                self._ctx.workspace_path,
                credential_store=self._credentials,
            )
            is not None
        )
        goes = await asyncio.to_thread(reply_goes, self._ctx.workspace_path, msg, prefs)
        # The person this turn acts for: its tools and its knowledge recall are held to their rights
        acting = await asyncio.to_thread(acting_for_turn, self._ctx.workspace_path, msg.routing.metadata, data_user_id)
        # Per-message knowledge toggle (default on); the fan-out edge skips retrieval when off.
        knowledge_enabled = routing_uses_knowledge(msg.routing.metadata) and acting.reach(KNOWLEDGE_SEE) != "no"
        # Tools on for the turn: the main switch AND no per-message opt-out. Off => only the tools available always.
        tools_enabled = bool(prefs.chat.tools_enabled) and routing_tools_enabled(
            msg.routing.metadata
        )
        offered = tools_offered(self._tool_registry, acting, tools_enabled, prefs.chat.tools_off)
        descriptions = await turn_descriptions(self._tool_registry, offered, acting)
        if not acting.owner:
            log.fineinfo(f"{LOG_IN} tools for {acting.name} — {len(offered)} offered", tools=offered)

        ch = await asyncio.to_thread(self._load_character_for_channel, character_id)
        system_prompt = effective_character_system_prompt(ch)
        # Phase 7b step 5: the character's AI profiles (in order, each with its fallbacks), else
        # the chat job's profile (llm.chat_profile). A profile at its limit is passed over for its fallback, as for
        # an app's ask; the limits read AI usage, so the walk runs off the loop.
        limits = JobLimits(self._ctx.workspace_path, "chat")
        llm_entry = await asyncio.to_thread(
            resolve_character_llm,
            ch.ai_profiles,
            prefs,
            self._ctx.workspace_path,
            credential_store=self._credentials,
            limits=limits,
        )
        if llm_entry is None:
            if limits.stopped:
                await self._send_limit_reply(msg, limits)
                await self._turn_never_ran(inbound_pk, "ai_limit_used", "Hiro's AI limit was used; it said so.")
            else:
                await self._send_no_llm_reply(msg)
                await self._turn_never_ran(inbound_pk, "no_chat_model", "No chat model is set; Hiro said so.")
            return

        try:
            compiled = self._get_or_compile(llm_entry, system_prompt)
        except Exception as exc:
            log.error(
                f"❌ Agent build failed — {peer} · {comm_kind(msg)}",
                error=str(exc),
                **comm_extras(msg, character_id=character_id, model_id=llm_entry.model_id),
                exc_info=True,
            )
            await self._send_build_failed_reply(msg)
            await self._turn_never_ran(inbound_pk, "agent_build_failed", "Hiro could not start; it said so.")
            return

        log.info(
            f"{LOG_IN} graph run — {peer} · {comm_kind(msg)} · voice_reply={'yes' if goes.voice else 'no'}",
            **comm_extras(
                msg,
                thread_id=thread_id,
                character_id=character_id,
                model_id=llm_entry.model_id,
            ),
        )

        # Initial state. ``inbound_envelope`` carries bytes (audio body) into
        # the ingest node; ingest splits them out into per-modality fan-out
        # inputs and gather clears them so they never persist in checkpoint.
        initial_state = {
            "inbound_id": msg.routing.id,
            "chat_channel_id": channel_id,
            "thread_id": thread_id,
            "character_id": character_id,
            "data_user_id": data_user_id,
            "model_id": llm_entry.model_id,
            "request_voice_reply": goes.voice,
            "voice_alone": goes.alone,
            # The reply's own feeling goes with its voice (the owner's switch turns off a reply's, wherever it shows)
            "voice_feels": bool(ch.emotions_enabled and prefs.feelings.reply_feeling),
            "voice_input_allowed": voice_input_allowed,
            "knowledge_enabled": knowledge_enabled,
            "tools_enabled": tools_enabled,
            "tools_offered": offered,
            "tool_descriptions": descriptions,
            "tool_lines": turn_tool_lines(self._tool_registry, offered),
            "live_tools": sorted(self._tool_registry.hiro_live_tool_names()) if self._tool_registry is not None else [],
            # The limits on this turn: rounds of tools before the last answer, counted from 0
            "max_tool_rounds": int(prefs.chat.max_tool_rounds),
            "tool_rounds": 0,
            # The character's feelings on, and the mind names them: the reply's last answer gives one beside its words
            # (Row 1 - Body). With the decision model's way, the reply is plain words and the picker reads them
            "feelings": bool(ch.emotions_enabled) and self._mind_names_feelings(),
            # The character's feelings on, and a reaction switch: Hiro reacts while it thinks (Row 1 - Body)
            "reacts": bool(ch.emotions_enabled) and self._reacts(),
            "routing_metadata": dict(msg.routing.metadata or {}),
            "inbound_envelope": msg.model_dump(mode="json"),
            "transcripts": [],
            "visions": [],
            "errors": [],
            "messages": [],
        }
        ledger_run_id = f"chat-{msg.routing.id}"
        turn_copy = turn_copy_id(msg.routing.id)
        config = {
            "run_id": langsmith_run_id(ledger_run_id),
            "run_name": "chat",
            "tags": [
                f"character:{character_id}",
                f"chat_channel_id:{channel_id}",
                f"voice_input:{bool(voice_input_allowed)}",
            ],
            "metadata": {"ledger_run_id": ledger_run_id},
            # Hiro's copy holds only this turn (Ground B, phase 8): its history comes from the chat
            "configurable": {"thread_id": turn_copy, "run_id": ledger_run_id},
            "recursion_limit": 2 * int(prefs.chat.max_tool_rounds) + _TURN_STEPS_BESIDES_TOOLS,
        }
        # The time the turn has for its reply (chat.turn_time_limit_s); once the reply is out, the after-reply limit.
        time_limit_s = float(prefs.chat.turn_time_limit_s)
        deadline = asyncio.timeout(time_limit_s)
        reply_out_ms: int | None = None
        reply_id = ""
        # Whether what the reply did with the skills is still to be kept: from when the person has the reply until it is
        skills_due = False

        # Register per-run state slot for the subscriber, with the message's saved row.
        self._comm.graph_subscriber.begin_run(msg, inbound_pk)

        routing_metadata = dict(msg.routing.metadata or {})
        input_preview = _message_input_preview(msg)
        output_preview = ""
        terminal_status = "completed"
        terminal_decision = "completed"
        terminal_detail = "text_reply"
        terminal_error = ""
        # The per-turn ledger sink lives on the graph's AgentServices — ``ChatAgentGraph`` exposes no
        # ``_ledger_sink`` attribute, so the old ``getattr(self._graph, "_ledger_sink", None)`` always
        # resolved to None: no RunAccumulator was opened, so chat turns wrote NO ``@run`` aggregate
        # row (→ they vanished from the Graph Runs list) and ``current_run`` was never set (→ a memory
        # ingest couldn't nest under the turn). Read it from services, the same sink the nodes use.
        ledger_sink = getattr(getattr(self._graph, "services", None), "ledger_sink", None)
        # What every turn runs under (agent_graph/turn_scope.py), the same for a wake's initiation turn: its run in
        # the ledger; AI usage files its calls under the person who wrote it (Phase 7b: the inbound check's writer);
        # every tool Hiro runs is held to that person's rights (Permissions phase 4); every model call (Hiro's, the
        # reminder agent's) takes its wait from the turn's clock
        scope = TurnScope(
            sink=ledger_sink,
            run_id=ledger_run_id,
            inbound_id=msg.routing.id,
            chat_channel_id=channel_id,
            device_id=str(
                getattr(msg.routing, "sender_id", "")
                or routing_metadata.get("device_id")
                or ""
            ),
            user_id=str(routing_metadata.get("user_id") or ""),
            character_id=character_id,
            person_id=str(routing_metadata.get(PERSON_ID_METADATA_KEY) or ""),
            acting=acting,
            deadline=deadline,
        ).begin()
        accumulator = scope.accumulator
        # The memory step hands its work here and it runs on after the turn; the reaction runs beside the turn and
        # hands on what it picked (agent_graph/after_turn.py)
        pending_after: list[asyncio.Task[Any]] = []
        after_token = after_turn.set(pending_after)

        async def reacted(event: str, payload: dict[str, Any]) -> None:
            await self._comm.graph_subscriber.dispatch(msg, event, {**payload, "inbound_msg_pk": inbound_pk})

        hand_on_token = hand_on.set(reacted)
        t0 = time.perf_counter()
        started_at = utc_now()
        try:
            async with deadline:
                async for stream_mode, chunk in compiled.astream(
                    initial_state,
                    config=config,
                    stream_mode=["updates", "custom"],
                ):
                    if stream_mode == "custom":
                        event_name = chunk.get("event")
                        payload = chunk.get("payload") or {}
                        if isinstance(event_name, str):
                            if reply_out_ms is None and _reply_is_out(event_name, payload):
                                # The person has the reply: the time limit is for the reply. What is left (the voice)
                                # gets the after-reply limit; memory's save was handed off to run after the turn.
                                reply_out_ms = int((time.perf_counter() - t0) * 1000)
                                reply_id = str(payload.get("reply_id") or "")
                                self._warn_if_slow(msg, peer, reply_out_ms, time_limit_s)
                                deadline.reschedule(asyncio.get_running_loop().time() + time_limit_s * AFTER_REPLY_SHARE)
                            if event_name == GRAPH_RUN_COMPLETED:
                                terminal_status = "completed"
                                terminal_decision = "completed"
                                terminal_detail = "emoji_alone" if payload.get("emoji") else "text_reply"
                                terminal_error = ""
                            elif event_name == GRAPH_RUN_FAILED:
                                terminal_status = "failed"
                                terminal_decision = "failed"
                                terminal_detail = str(
                                    payload.get("code") or "reply_generation_failed"
                                )
                                terminal_error = terminal_detail
                            # Only a reply of Hiro's own words keeps what it read and left: one that failed before
                            # anything of it reached the person changes nothing
                            skills_due = skills_due or event_name in _ANSWERS
                            await self._comm.graph_subscriber.dispatch(
                                msg, event_name, payload,
                            )
                            if skills_due and event_name in _ANSWERS:
                                await self._keep_skills(msg.routing.id, character_id, scope.skills)
                                skills_due = False
                    elif stream_mode == "updates":
                        input_preview = input_preview or _update_text_preview(chunk, "user_text")
                        output_preview = (output_preview or _update_text_preview(chunk, "reply_text")
                                          or _update_text_preview(chunk, "emoji_alone"))
                    # ``updates`` chunks are useful for fineinfo only; per-node
                    # human-first lines are emitted by the nodes themselves.
        except asyncio.CancelledError:
            terminal_status = "cancelled"
            terminal_decision = "cancelled"
            terminal_detail = "cancelled"
            terminal_error = "cancelled"
            raise
        except Exception as exc:
            if isinstance(exc, TimeoutError) and deadline.expired() and reply_out_ms is not None:
                # Expected: the voice reply ran past the after-reply limit. The person has the text, so the turn ends
                # completed; the voice is dropped and the conversation's next message stops waiting.
                terminal_detail = "after_reply_limit"
                log.warning(
                    f"⏱️ Voice reply dropped at the after-reply limit — {peer} · {comm_kind(msg)} · "
                    f"{time_limit_s * AFTER_REPLY_SHARE:g} s",
                    **comm_extras(msg, thread_id=thread_id, limit_s=time_limit_s * AFTER_REPLY_SHARE,
                                  elapsed_ms=int((time.perf_counter() - t0) * 1000)),
                )
                await self._end_turn_after_reply(compiled, msg, thread_id, channel_id, reply_id)
            elif isinstance(exc, TimeoutError) and deadline.expired():
                # Expected: the turn is stopped at its time limit. The person is told, and the history is left whole.
                terminal_status = terminal_decision = "failed"
                terminal_detail = terminal_error = "time_limit"
                log.warning(
                    f"⏱️ Turn stopped at its time limit — {peer} · {comm_kind(msg)} · {time_limit_s:g} s",
                    **comm_extras(
                        msg,
                        thread_id=thread_id,
                        limit_s=time_limit_s,
                        elapsed_ms=int((time.perf_counter() - t0) * 1000),
                    ),
                )
                await self._close_turn_at_time_limit(compiled, msg, thread_id, channel_id)
            elif isinstance(exc, GateLimitReached):
                # Expected: a round of the reply found its AI profile, and every backup, at its limit (each round is
                # checked, services/ai_ask/gate.py). The person reads which limit, as at a turn's start.
                terminal_status = terminal_decision = "failed"
                terminal_detail = terminal_error = "ai_limit"
                log.warning(
                    f"⚠️ Turn stopped at the AI limit — {peer} · {comm_kind(msg)}",
                    **comm_extras(msg, thread_id=thread_id, why=exc.why,
                                  elapsed_ms=int((time.perf_counter() - t0) * 1000)),
                )
                await self._close_turn_with(compiled, msg, thread_id, channel_id, limit_words(exc.why), "ai_limit")
            else:
                terminal_status = terminal_decision = "failed"
                terminal_detail = "reply_generation_failed"
                terminal_error = _error_slug(exc)
                log.error(
                    "❌ graph failed — %s · %s",
                    peer, comm_kind(msg),
                    error=str(exc), exc_info=True,
                )
                await self._comm.graph_subscriber.dispatch(
                    msg,
                    GRAPH_RUN_FAILED,
                    {
                        "inbound_id": msg.routing.id,
                        "chat_channel_id": channel_id,
                        "code": "reply_generation_failed",
                        "message": "I couldn't finish generating a reply.",
                    },
                )
        finally:
            after_turn.reset(after_token)
            hand_on.reset(hand_on_token)
            if accumulator is not None:
                run_row = {
                    "status": terminal_status,
                    "error_code": terminal_error,
                    "decision_kind": terminal_decision,
                    "decision_detail": terminal_detail,
                    "input_preview": input_preview,
                    "output_preview": output_preview,
                }
                if pending_after:
                    # The run's record closes once its memory step is done, as when that step ran inside the turn:
                    # Graphiti's rows nest under the run and its totals count them
                    tasks.keep(
                        _close_run_after(pending_after, accumulator, ledger_run_id, run_row),
                        name=f"close-run-{ledger_run_id}",
                    )
                else:
                    _close_run(accumulator, ledger_run_id, run_row)
            scope.end()
            await self._remove_turn_copy(turn_copy, msg.routing.id)
            if skills_due:  # the turn was cut off just as its reply went out
                await self._keep_skills(msg.routing.id, character_id, scope.skills)
            tools_used = self._comm.graph_subscriber.tools_of(msg.routing.id)
            await self._comm.graph_subscriber.end_run(msg.routing.id)
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            log.fineinfo(
                f"graph done — {peer} · {comm_kind(msg)} · {elapsed_ms}ms",
                **comm_extras(msg, thread_id=thread_id, elapsed_ms=elapsed_ms),
            )
            # The Events page: the turn's step on its message's event, and how it ended (off the loop, never fails)
            recorded = tasks.keep(
                asyncio.to_thread(
                    _record_turn, Path(self._ctx.workspace_path), msg.routing.id, started_at, elapsed_ms,
                    terminal_status, terminal_detail, input_preview, output_preview, _turn_ai(accumulator),
                    tools_used,
                ),
                name=f"events-turn-{msg.routing.id}",
            )
            if pending_after and accumulator is not None:
                # Its tokens then count the memory step too, which runs on after the reply
                tasks.keep(
                    _turn_ai_after(pending_after, recorded, Path(self._ctx.workspace_path), msg.routing.id,
                                   accumulator),
                    name=f"events-turn-ai-{msg.routing.id}",
                )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _compile_key(self, llm_entry, system_prompt: str, graph: str = "chat-graph-v1") -> tuple[Any, ...]:
        fp = hashlib.sha256(_with_profile_instructions(system_prompt, llm_entry).encode("utf-8")).hexdigest()
        # Phase 7b step 5: the AI profile (and its context window) is part of the key, so an
        # edited profile takes effect on the next turn without a restart.
        return (
            getattr(llm_entry, "profile_id", ""),
            llm_entry.model_id,
            round(float(llm_entry.temperature), 6),
            int(llm_entry.max_tokens),
            getattr(llm_entry, "thinking", None),
            getattr(llm_entry, "num_ctx", None),
            graph,
            fp,
        )

    def _langchain_tools_for_agent(self) -> list[Any]:
        """Hiro's tools (the commands available to Hiro) as LangChain StructuredTools."""
        reg = self._tool_registry
        if reg is None:
            return []
        from ..tools.langchain_adapter import to_langchain_list

        tools = reg.hiro_tools()
        log.info(
            "✅ Hiro's tools bound — HiroServer",
            count=len(tools),
            total=len(reg.tool_instances()),
            names=[t.name for t in tools],
            always=sorted(reg.hiro_always_tool_names()),
        )
        return to_langchain_list(tools)

    def _get_or_compile(self, llm_entry, system_prompt: str):
        key = self._compile_key(llm_entry, system_prompt)
        compiled = self._compiled_cache.get(key)
        if compiled is not None:
            self._compiled_cache.move_to_end(key)
            return compiled

        assert self._graph is not None
        log.fineinfo(
            "Building agent — chat · %s",
            llm_entry.model_id,
            temperature=llm_entry.temperature,
            max_tokens=llm_entry.max_tokens,
        )
        # Through the AI gate: each call is counted under the AI profile that runs it. The profile's backups follow
        # it, each try within its share of the turn's clock (Ground B).
        model = self._with_backups(llm_entry, "chat", what="Hiro's reply")
        # Tools are bound into the compiled graph once and memoized; per-turn enable/disable is a
        # runtime decision (state["tools_enabled"]) handled in call_model, not a recompile.
        if self._lc_agent_tools is None:
            self._lc_agent_tools = self._langchain_tools_for_agent()
        reg = self._tool_registry
        compiled = self._graph.build(
            ChatGraphConfig(
                model=model,
                tools=self._lc_agent_tools,
                # Live tools' older results reach the model as out of date (Tool.agent_live).
                live_tool_names=reg.hiro_live_tool_names() if reg is not None else frozenset(),
                model_id=llm_entry.model_id,
                system_prompt=_with_profile_instructions(system_prompt, llm_entry),
                temperature=llm_entry.temperature,
                max_tokens=llm_entry.max_tokens,
                thinking=getattr(llm_entry, "thinking", None),
            )
        )
        self._compiled_cache[key] = compiled
        self._compiled_cache.move_to_end(key)
        while len(self._compiled_cache) > self._compiled_cache_max:
            self._compiled_cache.popitem(last=False)
        return compiled

    # ------------------------------------------------------------------
    # The initiation turn (Hiro Row 1 - Mind B)
    # ------------------------------------------------------------------

    def _compile_initiation(self, resolved: Any, character_text: str, reaching_out: str) -> "CompiledStateGraph":
        """The initiation turn's graph for this model and character, kept beside the replies' graphs. Its system
        message is the wake's own (``wake_prompt.wake_system``): the character's text with the AI profile's extra
        instructions, then the character's text on how it reaches out."""
        from ..services.initiation.turn import JOB
        from .agent_graph.wake_prompt import wake_system

        system_prompt = wake_system(_with_profile_instructions(character_text, resolved), reaching_out)
        key = self._compile_key(resolved, system_prompt, "initiation-graph-v1")
        compiled = self._compiled_cache.get(key)
        if compiled is not None:
            self._compiled_cache.move_to_end(key)
            return compiled
        assert self._graph is not None
        reg = self._tool_registry
        compiled = self._graph.build_initiation(
            ChatGraphConfig(
                # Through the AI gate as the job's own use, with its profile's backups, as a reply's model is
                model=self._with_backups(resolved, JOB, what="the initiation turn"),
                # The one tool a turn with no person may use (reading a skill): no other is in its graph at all.
                # The reply's own tool, which only reads, as a wake is told of it
                tools=self._wake_tools(),
                live_tool_names=reg.hiro_live_tool_names() if reg is not None else frozenset(),
                model_id=resolved.model_id,
                system_prompt=system_prompt,
                temperature=resolved.temperature,
                max_tokens=resolved.max_tokens,
                thinking=getattr(resolved, "thinking", None),
            )
        )
        self._compiled_cache[key] = compiled
        while len(self._compiled_cache) > self._compiled_cache_max:
            self._compiled_cache.popitem(last=False)
        return compiled

    def _wake_tools(self) -> list[Any]:
        """What the initiation turn may call: reading a skill, in a wake's own words, while ``skill_read`` is one of
        Hiro's tools."""
        from ..services.skills.loaded import TOOL_NAME
        from ..tools.langchain_adapter import to_langchain
        from ..tools.skills import WakeSkillReadTool

        reg = self._tool_registry
        if reg is None or all(t.name != TOOL_NAME for t in reg.hiro_tools()):
            return []
        return [to_langchain(WakeSkillReadTool())]

    async def initiation_turn(self, ask: "Ask") -> "Answer":
        """Run the initiation turn for one wake: the reply's own reasoning with the wake's way in
        (``ChatAgentGraph.build_initiation``), for the person, in their conversation with the character.

        It runs as a reply does (``TurnScope``): under the person's rights, on the turn's time limit, with its run in
        the ledger. Its AI calls are spent as something Hiro started for the person, so the permission gate's
        most-spent limit counts them. It sends and writes nothing: the wake does what the decision says.

        InitiationError when there is no decision to use, with words for a person (logged here, once)."""
        from ..domain.character import effective_character_system_prompt
        from ..domain.preferences import resolve_job_model
        from ..domain.said import USE_STARTED
        from ..services.ai_ask.gate import spending
        from ..services.initiation.turn import JOB, Answer, Decision, InitiationError, record_of, tuning_of
        from ..services.skills.loaded import TOOL_NAME
        from .agent_graph.nodes.initiation import UnreadableDecision

        if self._graph is None:
            log.info(f"Initiation: no turn for {ask.person} — Hiro is still starting")
            raise InitiationError("The initiation turn waits: Hiro is still starting.", waits=True)
        path = self._ctx.workspace_path
        prefs = self._current_preferences()
        reg = self._tool_registry
        ch = await asyncio.to_thread(self._load_character_for_channel, ask.character_id)
        # The person the turn is for: its one tool is held to their rights, as in a turn they wrote
        acting = await asyncio.to_thread(acting_for, path, person_id=ask.person_id, name=ask.person,
                                         user_id=ask.user_id, owner=ask.owner)
        # Of the tools every turn of this person is offered, the one that only reads Hiro's own skills
        offered = [name for name in tools_offered(reg, acting, False, prefs.chat.tools_off) if name == TOOL_NAME]
        limits = JobLimits(path, JOB)
        # Off the loop: the limits read AI usage
        resolved = await asyncio.to_thread(resolve_job_model, prefs, path, JOB, credential_store=self._credentials,
                                           limits=limits)
        if resolved is None:
            if limits.stopped:
                log.info(f"Initiation: no turn for {ask.person} — its AI limit is used", why=limits.words())
                raise InitiationError(f"The initiation turn waits: its AI limit is used ({limits.words()}).",
                                      waits=True, limit=True)
            log.info(f"Initiation: no turn for {ask.person} — no AI profile whose provider is set up")
            raise InitiationError("The initiation turn is off: it has no AI profile whose provider is set up.",
                                  waits=True)
        try:
            compiled = self._compile_initiation(resolved, effective_character_system_prompt(ch), ch.reaching_out or "")
        except Exception as exc:
            log.error(f"❌ Initiation: the turn's graph can't be built — no turn for {ask.person}",
                      model_id=resolved.model_id, error=str(exc), exc_info=True)
            raise InitiationError("The initiation turn is off: its model can't be used.", waits=True) from exc

        run_id = f"wake-{ask.wake_id}"
        state = {
            "inbound_id": "",  # nobody wrote: the history is the whole conversation so far
            "chat_channel_id": ask.channel_id,
            "character_id": ask.character_id,
            # The character's own text on how it starts a conversation: in the system message, and on the record
            "reaching_out": ch.reaching_out,
            "data_user_id": ask.user_id,
            # Whose counts of what Hiro started the prompt shows: the gate's, for this person
            "person_id": ask.person_id,
            "model_id": resolved.model_id,
            "tools_enabled": bool(offered),
            "tools_offered": offered,
            "tool_descriptions": await turn_descriptions(reg, offered, acting),
            # No tool lines: those are the reply's instructions, and the wake's prompt is its own
            "live_tools": sorted(reg.hiro_live_tool_names()) if reg is not None else [],
            "max_tool_rounds": int(prefs.chat.max_tool_rounds),
            "tool_rounds": 0,
            # The character's feelings on, and the mind names them: the decision gives one with its message (Row 1 -
            # Body). With the decision model's way, the picker reads the message
            "feelings": bool(ch.emotions_enabled) and self._mind_names_feelings(),
            "routing_metadata": {PERSON_NAME_METADATA_KEY: ask.person},
            "errors": [],
            "messages": [],
        }
        config = {
            "run_id": langsmith_run_id(run_id),
            "run_name": "initiation",
            "tags": [f"character:{ask.character_id}", f"chat_channel_id:{ask.channel_id}"],
            "metadata": {"ledger_run_id": run_id},
            "configurable": {"run_id": run_id},
            "recursion_limit": 2 * int(prefs.chat.max_tool_rounds) + _TURN_STEPS_BESIDES_TOOLS,
        }
        # The time a turn has (chat.turn_time_limit_s), a wake's as a reply's
        time_limit_s = float(prefs.chat.turn_time_limit_s)
        deadline = asyncio.timeout(time_limit_s)
        scope = TurnScope(sink=self._graph.services.ledger_sink, run_id=run_id, chat_channel_id=ask.channel_id,
                          user_id=str(ask.user_id), character_id=ask.character_id, person_id=ask.person_id,
                          acting=acting, deadline=deadline, wake=True).begin()
        row = {"status": "failed", "error_code": "", "decision_kind": "failed", "decision_detail": "",
               "input_preview": "wake", "output_preview": ""}
        started = time.perf_counter()
        # The turn's state as its last finished step left it: a turn that fails keeps what it had been shown, for the
        # wake's record (a fix: a failed wake showed nothing of it)
        final: dict[str, Any] = dict(state)
        try:
            with story.step("initiation.turn", area="INITIATION", line=False, run_id=run_id):
                try:
                    async with deadline:
                        with spending(use=USE_STARTED, person_id=ask.person_id, label="Initiation turn"):
                            async for values in compiled.astream(state, config=config, stream_mode="values"):
                                final = values
                    decision = Decision.model_validate(final.get("decision") or {})
                except asyncio.CancelledError:
                    row.update(status="cancelled", error_code="cancelled", decision_kind="cancelled",
                               decision_detail="cancelled")
                    raise
                except GateLimitReached as exc:
                    # Expected: its profile, and every backup, reached its AI limit (each call is checked)
                    row.update(error_code="ai_limit", decision_detail="ai_limit")
                    log.warning(f"⚠️ Initiation: no turn for {ask.person} — the AI limit is used",
                                model_id=resolved.model_id, why=exc.why)
                    raise InitiationError(f"The initiation turn waits: its AI limit is used ({exc.why}).",
                                          waits=True, limit=True) from exc
                except UnreadableDecision as exc:
                    row.update(error_code="unreadable_decision", decision_detail="unreadable_decision")
                    log.warning(f"⚠️ Initiation: the turn's answer can't be read — nothing sent to {ask.person}",
                                model_id=resolved.model_id, error=str(exc),
                                elapsed_ms=int((time.perf_counter() - started) * 1000))
                    raise InitiationError("The initiation turn's answer couldn't be read, so nothing was sent.") from exc
                except Exception as exc:
                    if isinstance(exc, TimeoutError) and deadline.expired():
                        # Expected: the turn is stopped at its time limit, as a reply is
                        row.update(error_code="time_limit", decision_detail="time_limit")
                        log.warning(f"⏱️ Initiation: the turn stopped at its time limit — nothing sent to "
                                    f"{ask.person} · {time_limit_s:g} s", model_id=resolved.model_id,
                                    limit_s=time_limit_s)
                        raise InitiationError("The initiation turn took longer than a turn is allowed, so nothing "
                                              "was sent.") from exc
                    # The provider failed (a paid call that may have run), or a step of the graph did
                    row.update(error_code=_error_slug(exc), decision_detail="turn_failed")
                    log.warning(f"⚠️ Initiation: the turn failed — nothing sent to {ask.person}",
                                model_id=resolved.model_id, error_type=type(exc).__name__, error=str(exc),
                                elapsed_ms=int((time.perf_counter() - started) * 1000), exc_info=True)
                    raise InitiationError("The initiation turn's AI couldn't be reached, so nothing was sent.") from exc
            speaks = bool(decision.speak and decision.message.strip())
            row.update(status="completed", decision_kind="completed", decision_detail="speak" if speaks else "quiet",
                       output_preview=_preview(decision.message if speaks else decision.silence_reason))
        except InitiationError as exc:
            exc.shown = record_of(final, person=ask.person, character=ch.name)
            exc.tuning = tuning_of(resolved)
            raise
        finally:
            scope.close_run(row)
            scope.end()
        skill_id = str((final.get("decision") or {}).get("skill") or "")
        skill = await asyncio.to_thread(_skill_by_id, path, skill_id) if skill_id else None
        log.info(f"Initiation: the turn for {ask.person} {'speaks' if speaks else 'stays quiet'}",
                 model_id=resolved.model_id, skill=skill_id, elapsed_ms=int((time.perf_counter() - started) * 1000))
        return Answer(decision=decision, skill=skill, character=ch.name,
                      shown=record_of(final, person=ask.person, character=ch.name), tuning=tuning_of(resolved))

    def _with_backups(self, llm_entry: Any, use: str, *, what: str) -> backups.WithBackups:
        """The model ``llm_entry`` names and its profile's usable backups, each through the AI gate for ``use``."""
        return backups.for_job(self._ctx.workspace_path, llm_entry, use, prefs=self._current_preferences(), what=what,
                               credential_store=self._credentials)

    def _load_character_for_channel(self, character_id: str):
        from ..domain.character import default_character_id, load_character_from_disk

        wp = self._ctx.workspace_path
        cid = (character_id or "").strip() or default_character_id(wp)
        try:
            return load_character_from_disk(wp, cid)
        except FileNotFoundError:
            fallback = default_character_id(wp)
            log.warning(
                "⚠️ Character folder missing — using default character",
                requested=cid, fallback=fallback,
            )
            return load_character_from_disk(wp, fallback)

    def _resolve_thread_character(self, msg: UnifiedMessage) -> tuple[str, int, str, int]:
        """Return ``(thread_id, channel_id, character_id, data_user_id)`` for this conversation."""
        from ..domain.conversation_channel import resolve_chat_channel_from_metadata

        channel = resolve_chat_channel_from_metadata(
            self._ctx.workspace_path, msg.routing.metadata,
        )
        return self._resolve_thread_character_for(channel)

    async def _remove_turn_copy(self, thread_id: str, message_id: str) -> None:
        """A turn's end: its tool calls left open go to its message's tool record, then Hiro's copy of the turn is
        removed (the next turn reads its history from the chat). Never raises: a copy left is removed at the next
        start."""
        checkpointer = self._checkpointer
        if checkpointer is None:
            return
        try:
            cut = await history_repair.cut_calls(checkpointer, thread_id)
            if cut:
                await asyncio.to_thread(chat_history.record_cut_tools, self._ctx.workspace_path, message_id, cut)
                log.warning(f"🩹 Turn ended with {len(cut)} tool call(s) cut off — the next turn's history says so",
                            msg_id=message_id, tools=[c["name"] for c in cut])
            await checkpointer.adelete_thread(thread_id)
        except Exception:
            log.error("❌ Hiro's copy of a turn not removed — the next start removes it", msg_id=message_id,
                      exc_info=True)

    async def _keep_skills(self, message_id: str, character_id: str, skills: Any) -> None:
        """A reply reached its person: the skills it read are in use from their message on, and those it left are
        over, written together in the skills' record (the harness plan, phase 1). One switched off while Hiro wrote is
        in no use. Never raises: a record that couldn't be kept leaves the skills as they were before the reply."""
        from ..domain import skill_uses
        from ..services.skills import registry

        if not skills.read and not skills.left:
            return
        try:
            off = await asyncio.to_thread(registry.switched_off, self._ctx.workspace_path)
            read = [skill for skill in skills.read if skill not in off]
            kept = await asyncio.to_thread(skill_uses.write_reply, self._ctx.workspace_path, character_id=character_id,
                                           message_id=message_id, read=read, left=dict(skills.left))
        except Exception:
            log.error("❌ The skills a reply read and left couldn't be kept — the next turns have them as before it",
                      msg_id=message_id, read=list(skills.read), left=list(skills.left), exc_info=True)
            return
        if kept:
            log.info("Skills: a reply's skills are kept", msg_id=message_id, read=read,
                     left={skill: leave.why for skill, leave in skills.left.items()})
        else:
            log.info("Skills: nothing kept of a reply's skills — its conversation was cleared", msg_id=message_id)

    async def _remove_past_copies(self, checkpointer: Any) -> None:
        """At start, no turn runs: every copy left is a past one (a crash's, or every turn's from before phase 8).
        A turn's open tool calls go to its message's tool record first; then every copy is removed, and the file
        gives the space back. Never raises: the turns read their history from the chat either way."""
        try:
            await checkpointer.setup()
            async with checkpointer.conn.execute("SELECT DISTINCT thread_id FROM checkpoints") as cursor:
                threads = [str(row[0]) for row in await cursor.fetchall()]
            if not threads:
                return
            for thread_id in threads:
                message_id = message_of_turn_copy(thread_id)
                if message_id:
                    cut = await history_repair.cut_calls(checkpointer, thread_id)
                    await asyncio.to_thread(chat_history.record_cut_tools, self._ctx.workspace_path, message_id, cut)
            for table in ("writes", "checkpoints"):
                await checkpointer.conn.execute(f"DELETE FROM {table}")  # noqa: S608 — fixed names
            await checkpointer.conn.commit()
            await checkpointer.conn.execute("VACUUM")
            log.info(f"Hiro's past copies removed — {len(threads)} conversation(s) or turn(s); each turn reads its "
                     "history from the chat", copies=len(threads))
        except Exception:
            log.error("❌ Hiro's past copies not removed — they are not read; the next start tries again",
                      exc_info=True)

    async def write_as_character(self, chat_channel_id: int | None, instruction: str, *, plain_ending: str = "",
                                 feels: bool = False) -> Written:
        """One message written by a character, outside any chat turn: its text, the character's name, and the
        feeling it named beside the text.

        Phase 5's notify with style "character": Hiro tells someone something in its
        own voice. The character is the one of ``chat_channel_id``'s conversation (the
        owner's General), or the default character for someone with no conversation.
        Uses the character's own AI profile, like its replies. Raises when
        there's no chat model or the model call fails; the caller reports it.

        ``feels``: the kind of message carries a feeling (a reminder, a check-in). With the character's feelings on
        too, the call answers in ``WordedForm`` (its message, and the feeling beside it); otherwise in plain words,
        the instruction closed by ``plain_ending`` (Hiro Row 1 - Body).
        """
        from langchain_core.messages import HumanMessage, SystemMessage

        from ..domain.character import effective_character_system_prompt
        from ..domain.preferences import resolve_character_llm
        from hiro_memory.replies import normalize_reply_content

        # Database and file reads: off the loop (Ground B)
        _thread, _character_id, ch = await asyncio.to_thread(self._conversation_character, chat_channel_id)
        in_form = bool(feels and ch.emotions_enabled) and self._mind_names_feelings()
        if not in_form and plain_ending:
            instruction = f"{instruction} {plain_ending}"
        limits = JobLimits(self._ctx.workspace_path, "chat")
        llm_entry = await asyncio.to_thread(
            resolve_character_llm,
            ch.ai_profiles,
            self._current_preferences(),
            self._ctx.workspace_path,
            credential_store=self._credentials,
            limits=limits,
        )
        if llm_entry is None:
            if limits.stopped:
                raise RuntimeError(f"{ch.name}'s AI limit is used: {limits.words()}")
            raise RuntimeError(f"{ch.name} has no chat model set")
        # Through the AI gate: counted under the AI profile that runs it, spent as the caller says (notify: the app
        # that asked, for the person told). Ground B: within a limit of its own (the house's turn limit), the
        # profile's backups inside it; past it the caller sends its plain words.
        limit_s = float(self._current_preferences().chat.turn_time_limit_s)
        t0 = time.perf_counter()
        try:
            model = await asyncio.to_thread(self._with_backups, llm_entry, "notify", what=f"{ch.name} wording a message")
            if in_form:
                model, form = _in_worded_form(model)
                instruction = f"{instruction}{form}"
            async with backups.within(limit_s):
                reply = await model.ainvoke(
                    [
                        SystemMessage(content=_with_profile_instructions(effective_character_system_prompt(ch),
                                                                         llm_entry)),
                        HumanMessage(content=instruction),
                    ]
                )
        except TimeoutError as exc:
            log.warning(
                f"⏱️ Writing a message took past its limit — {ch.name} · notify · {limit_s:g} s",
                model=llm_entry.model_id, limit_s=limit_s, elapsed_ms=int((time.perf_counter() - t0) * 1000),
            )
            raise RuntimeError(f"{ch.name} took longer than {limit_s:g} s to word it") from exc
        except Exception as exc:
            log.error(
                f"❌ LLM failed writing a message — {ch.name} · notify",
                error=str(exc), model=llm_entry.model_id,
                elapsed_ms=int((time.perf_counter() - t0) * 1000), exc_info=True,
            )
            raise
        expression = None
        if in_form:
            text, expression, reply = _worded(reply, ch.name)
        else:
            text = normalize_reply_content(reply.content).strip()
        usage = getattr(reply, "usage_metadata", None) or {}
        log.info(
            f"✅ Message written — {ch.name} · notify",
            model=llm_entry.model_id,
            chars=len(text),
            tokens_in=usage.get("input_tokens"),
            tokens_out=usage.get("output_tokens"),
            elapsed_ms=int((time.perf_counter() - t0) * 1000),
            feeling=(expression or {}).get("feeling", ""),
        )
        if not text:
            raise RuntimeError(f"{ch.name}'s model wrote nothing")
        return Written(text, ch.name, expression)

    def character_of(self, chat_channel_id: int | None) -> Any:
        """The character of a conversation, or the default character with none. Blocking: database and file reads."""
        return self._conversation_character(chat_channel_id)[2]

    def _conversation_character(self, chat_channel_id: int | None) -> tuple[str, str, Any]:
        """``(thread id, character id, character)`` of a conversation, or the default character's with no
        conversation (thread id ""). Blocking: database and file reads."""
        from ..domain.conversation_channel import CHAT_CHANNEL_ID_METADATA_KEY, resolve_chat_channel_from_metadata

        thread_id, character_id = "", ""
        if chat_channel_id is not None:
            thread_id, _cid, character_id, _user = self._resolve_thread_character_for(
                resolve_chat_channel_from_metadata(
                    self._ctx.workspace_path, {CHAT_CHANNEL_ID_METADATA_KEY: chat_channel_id}
                )
            )
        return thread_id, character_id, self._load_character_for_channel(character_id)

    def _resolve_thread_character_for(self, channel: Any) -> tuple[str, int, str, int]:
        """``_resolve_thread_character`` for an already-resolved conversation channel."""
        from ..domain.character import default_character_id

        channel_id = int(channel.id)
        character_id = (channel.character_id or "").strip() or default_character_id(
            self._ctx.workspace_path,
        )
        return str(channel_id), channel_id, character_id, int(channel.user_id)

    async def _send_no_llm_reply(self, msg: UnifiedMessage) -> None:
        # Saved as a waiting row, like any reply (Ground B, phase 6): it went out with no row, and was lost offline
        await never_ran.reply(
            self._ctx, self._comm.enqueue_outbound, msg,
            "The agent is not available — no chat model is configured. "
            "Pick an AI profile for Hiro's chat in the admin (Preferences).",
            kind="no_chat_model",
        )

    async def _close_turn_at_time_limit(self, compiled: Any, msg: UnifiedMessage, thread_id: str, channel_id: int) -> None:
        """A turn stopped at its time limit ends cleanly: the person reads that it took too long (``_close_turn_with``)."""
        await self._close_turn_with(compiled, msg, thread_id, channel_id, TIME_LIMIT_WORDS, "time_limit")

    async def _close_turn_with(self, compiled: Any, msg: UnifiedMessage, thread_id: str, channel_id: int, words: str,
                               code: str) -> None:
        """A turn stopped before its reply (its time limit, its AI limit) ends cleanly: the person reads ``words`` (a
        reply, kept in the conversation), and the run is marked failed with ``code``. Its copy is removed with the turn
        (a tool call it cut off goes to the message's tool record first), and the next turn reads its history from the
        chat. The memory step never runs before the reply, so a stopped turn leaves its memory window waiting for the
        next one."""
        reply_id = f"reply-{uuid.uuid4()}"  # as memory_out names a reply
        await self._comm.graph_subscriber.dispatch(
            msg,
            GRAPH_REPLY_COMPLETED,
            {
                "inbound_id": msg.routing.id,
                "chat_channel_id": channel_id,
                "thread_id": thread_id,
                "reply_id": reply_id,
                "reply_text": words,
            },
        )
        await self._comm.graph_subscriber.dispatch(
            msg,
            GRAPH_RUN_FAILED,
            {
                "inbound_id": msg.routing.id,
                "chat_channel_id": channel_id,
                "code": code,
                "message": words,
            },
        )

    def _warn_if_slow(self, msg: UnifiedMessage, peer: str, reply_ms: int, time_limit_s: float) -> None:
        """A reply that went out inside the time limit but past ``SLOW_REPLY_SHARE`` of it: one warning, so a turn
        close to its limit shows in the problems before one is stopped (the turn's own timing line is below INFO)."""
        if reply_ms < time_limit_s * SLOW_REPLY_SHARE * 1000:
            return
        log.warning(
            f"🐢 Reply was slow — {peer} · {comm_kind(msg)} · {reply_ms / 1000:.1f} s (limit {time_limit_s:g} s)",
            **comm_extras(msg, elapsed_ms=reply_ms, limit_s=time_limit_s),
        )

    async def _end_turn_after_reply(self, compiled: Any, msg: UnifiedMessage, thread_id: str, channel_id: int,
                                    reply_id: str) -> None:
        """A turn whose voice ran past the after-reply limit ends completed: the person has the text reply, so the row
        says so (its finalize step, which would have, never ran). Its copy is removed with the turn."""
        await self._comm.graph_subscriber.dispatch(
            msg,
            GRAPH_RUN_COMPLETED,
            {"inbound_id": msg.routing.id, "chat_channel_id": channel_id, "reply_id": reply_id},
        )

    async def _send_limit_reply(self, msg: UnifiedMessage, limits: JobLimits) -> None:
        """Every AI profile the turn could run on is at its limit: the person reads which, and when it frees."""
        # Saved as a waiting row, like any reply (Ground B, phase 6): it went out with no row, and was lost offline
        await never_ran.reply(
            self._ctx, self._comm.enqueue_outbound, msg,
            limit_words(limits.words()),
            kind="ai_limit_used",
        )
        log.info(
            f"⬆️ Fallback reply enqueued — {comm_peer_label(msg, self._ctx)} · ai_limit",
            passed_over=limits.passed_over,
        )

    async def _send_build_failed_reply(self, msg: UnifiedMessage) -> None:
        # Saved as a waiting row, like any reply (Ground B, phase 6)
        await never_ran.reply(
            self._ctx, self._comm.enqueue_outbound, msg,
            "The assistant could not load its model for this conversation. "
            "Check workspace LLM configuration and try again.",
            kind="agent_build_failed",
        )

    def _log_agent_config(self) -> None:
        try:
            from ..domain.preferences import resolve_job_model

            prefs = self._current_preferences()
            llm = resolve_job_model(
                prefs, self._ctx.workspace_path, "chat",
                credential_store=self._credentials,
            )
            if llm:
                log.info(
                    "✅ Workspace chat default — %s · profile %s (characters may override)",
                    llm.model_id,
                    llm.profile_id or "-",
                    temperature=llm.temperature, max_tokens=llm.max_tokens,
                )
            else:
                log.error(
                    "❌ No chat LLM configured — replies will be canned fallbacks",
                )
        except Exception as exc:
            log.error("❌ Failed to load agent config", error=str(exc), exc_info=True)

    def _current_preferences(self):
        prefs_runtime = getattr(self._ctx, "preferences", None)
        if prefs_runtime is not None:
            return prefs_runtime.current
        from ..domain.preferences import load_preferences

        return load_preferences(self._ctx.workspace_path)

    @property
    def felt(self) -> FeltReplies | None:
        """Where a reply's feeling is handed to the voice that says it; None before the graph is up."""
        services = getattr(self._graph, "services", None)
        return services.felt if services is not None else None

    def _mind_names_feelings(self) -> bool:
        """Whether the mind names the feeling beside its words, the first way; else a decision model picks it from
        the finished words (``prefs.feelings.way``, Hiro Row 1 - Body phase 5). Not with both of the reply's switches
        off (phase 10): its words then go plain, with nothing asked beside them."""
        from ..domain.preferences.models_feelings import WAY_MIND

        feelings = self._current_preferences().feelings
        return feelings.way == WAY_MIND and bool(feelings.reply_feeling or feelings.reply_action)

    def _reacts(self) -> bool:
        """Whether one of the reaction's switches is on (``prefs.feelings.react_feeling``, ``react_action``; Hiro
        Row 1 - Body phase 10)."""
        feelings = self._current_preferences().feelings
        return bool(feelings.react_feeling or feelings.react_action)

    async def _handle_providers_changed(self, event: DomainEvent) -> None:
        """Refresh credential metadata from disk, drop compiled graphs, rebuild STT; vision and memory take the
        new key from their next call (``_memory_after_key_change``).

        ``CredentialStore`` publishes ``PROVIDERS_CHANGED`` after every credentials index
        write so admin/CLI mutations propagate without restarting HiroServer.
        """
        if event.workspace_path != self._ctx.workspace_path:
            return
        async with self._providers_change_lock:
            reason = event.payload.get("reason", "")
            log.info(
                "🔌 Providers updated — HiroServer · reloading agent bindings · providers.changed",
                reason=reason,
            )
            if self._credentials is not None:
                self._credentials.sync_providers_document_from_disk()
            self._compiled_cache.clear()
            if self._vision is not None:
                self._vision.invalidate_workspace_credentials()

            stt_ok = await self._attach_new_stt_service(context="providers change")
            memory_ok = await self._memory_after_key_change()
            if stt_ok and memory_ok:
                log.info(
                    "Providers change applied - services rebound; vision cache cleared",
                    stt_ok=stt_ok,
                    memory_ok=memory_ok,
                )
            elif stt_ok or memory_ok:
                log.warning(
                    "Providers change partially applied - services rebound",
                    stt_ok=stt_ok,
                    memory_ok=memory_ok,
                )
            else:
                log.warning(
                    "Providers change - service rebound failed",
                    stt_ok=stt_ok,
                    memory_ok=memory_ok,
                )

    async def _memory_after_key_change(self) -> bool:
        """A provider key changed: memory takes the new key from its next call, and is never closed for it.

        Fix: a key change rebuilt memory, closing the old service at once, while a memory save could still be writing
        through it. Nothing memory holds needs a rebuild for a key: its embedder and reranker build their client again
        when the keys change (``gate._Rebuilt``), and its chat models are only dropped here, so the next call builds
        them with the new key while a save in progress finishes with the model it has. With no memory yet (a new
        install before its key), it is built now.
        """
        if self._memory is None:
            return await self._attach_new_memory_service(context="providers change")
        forget = getattr(self._memory, "forget_models", None)
        if callable(forget):
            forget()
        if self._graph is not None and self._graph.services.memory_retrieval_models is not None:
            self._graph.services.memory_retrieval_models.clear()
        log.fineinfo("Memory takes the new key from its next call - HiroServer", context="providers change")
        return True

    async def _attach_new_stt_service(self, *, context: str) -> bool:
        """Build ``STTService`` from current prefs + credentials; swap onto graph."""
        from ..services.stt import create_stt_service

        try:
            new_stt = await asyncio.to_thread(
                create_stt_service,
                self._ctx.workspace_path,
                prefs=self._current_preferences(),
            )
        except Exception as exc:
            log.error(
                f"❌ STT rebuild failed — HiroServer · {context} · keeping previous instance",
                error=str(exc),
                exc_info=True,
            )
            return False

        self._stt = new_stt
        if self._graph is not None:
            self._graph.services.stt = new_stt
        log.fineinfo(
            "STT rebound — HiroServer",
            context=context,
            available=new_stt.is_available() if new_stt is not None else False,
        )
        return True

    async def _attach_new_memory_service(self, *, context: str) -> bool:
        """Build long-term memory from current prefs + credentials, then swap it in; the old one closes once its
        saves end.

        Ground B: the old memory was closed first, under a save still writing through it, and a build that failed
        left memory off until the next change. Now the new one is built while the old one serves (the graph database
        is shared and counted, so both may hold it), a failed build keeps the old one, and the old one is retired:
        it refuses new saves and closes when the ones it runs are done."""
        from ..services.memory import create_memory_service

        try:
            new_memory = await asyncio.to_thread(
                create_memory_service,
                self._ctx.workspace_path,
                self._current_preferences(),
                credential_store=self._credentials,
            )
        except Exception as exc:
            log.error(
                f"❌ Memory change didn't take — the memory in use stays · {context}",
                error=str(exc),
                exc_info=True,
            )
            return False

        old_memory = self._memory
        if old_memory is not None:
            self._retiring.add(old_memory)
            tasks.keep(self._retire_memory(old_memory), name="memory-retire")
        self._memory = new_memory
        self._ctx.memory_service = new_memory
        if self._graph is not None:
            self._graph.services.memory = new_memory
            # C2: drop the cached recall model too — a credential/provider change can leave the
            # model_id unchanged (so the spec key wouldn't self-invalidate) while its client holds
            # stale credentials. This choke point fires on both memory-pref and providers changes.
            cache = self._graph.services.memory_retrieval_models
            if cache is not None:
                cache.clear()
        log.fineinfo(
            "Memory rebound - HiroServer",
            context=context,
            available=new_memory is not None,
        )
        return True

    async def _retire_memory(self, memory: "MemoryService") -> None:
        """Close a memory a settings change replaced, once the saves it runs end (as long as they take)."""
        try:
            await _close_memory_service(memory)
        finally:
            self._retiring.discard(memory)

    async def _close_memories_at_stop(self) -> None:
        """At a stop, every memory (the one in use and any still retiring) closes once its saves end, within
        ``MEMORY_STOP_WAIT_S`` in all; a save still running then is named, and its window is saved again after the
        start (its conversation's place only moves once a window is written)."""
        memories = [m for m in (self._memory, *self._retiring) if m is not None]
        self._memory = None
        self._ctx.memory_service = None
        if not memories:
            return
        running = sum(int(getattr(m, "saves_in_progress", 0) or 0) for m in memories)
        if running:
            log.info(f"Memory: the stop waits for {running} save(s) in progress", wait_up_to_s=MEMORY_STOP_WAIT_S)
        await asyncio.gather(*(_close_memory_service(m, wait_s=MEMORY_STOP_WAIT_S) for m in memories),
                             return_exceptions=True)

    async def wait_stopped(self, timeout: float) -> None:
        """Wait for ``serve`` to finish stopping (its memory saves included), at most ``timeout`` seconds: the server
        cancels its parts only after it."""
        try:
            async with asyncio.timeout(timeout):
                await self._stopped.wait()
        except TimeoutError:
            log.warning("⚠️ Hiro didn't finish stopping in time — the server stops its parts anyway",
                        waited_s=timeout)

    async def _free_unused_voices(self, workspace_path: Path, changes: dict[str, tuple[Any, Any]]) -> None:
        """A voice in the home gives its graphics memory back once no reply is spoken with it."""
        from ..services.voice.home_memory import free_unused

        await free_unused(workspace_path, self._ctx.preferences.current, self._credentials)

    async def _reload_stt_on_change(
        self,
        workspace_path,
        changes: dict[str, tuple[Any, Any]],
    ) -> None:
        """Rebuild ``STTService`` after the transcription profile Hiro listens with changed.

        Called by ``PreferenceReactor`` for another pick (``llm.listen_profile``) or an edited profile
        (``listen.profiles``). Builds a fresh ``STTService`` and swaps it onto both the manager and the live graph
        so the next message uses the new model. A profile's languages and daily limit are read at each voice
        message, so they alone rebuild nothing.
        """
        if all(path.startswith("listen.") and path.endswith((".languages", ".max_cost_day")) for path in changes):
            return
        ok = await self._attach_new_stt_service(context="preferences.listen_profile")
        if ok:
            log.info(
                "✅ STT reloaded — preferences",
                changed=sorted(changes),
                available=self._stt.is_available() if self._stt is not None else False,
            )

    async def _reload_memory_on_change(
        self,
        workspace_path,
        changes: dict[str, tuple[Any, Any]],
    ) -> None:
        """Rebuild long-term memory after memory-related preferences change."""
        # Memory rides the shared Graphiti engine (mem0 → Graphiti, Phase 5): rebuild on its
        # feature toggle + recall knobs AND on any graph-engine pref change (models / embedder /
        # search). ``memory.extraction.*`` is read at runtime, so it needs no rebuild.
        relevant_paths = {"memory.enabled"}
        relevant_prefixes = ("memory.search.", "graph.")
        if not any(path in relevant_paths for path in changes) and not any(
            path.startswith(relevant_prefixes) for path in changes
        ):
            return
        ok = await self._attach_new_memory_service(context="preferences.memory")
        if ok:
            log.info(
                "Memory reloaded - preferences",
                paths=sorted(changes.keys()),
                available=self._memory is not None,
            )

    async def _evict_compiled_cache_on_llm_tuning_change(
        self,
        workspace_path,
        changes: dict[str, tuple[Any, Any]],
    ) -> None:
        """Drop compiled agent graphs after the chat job's AI profile pick changes."""
        self._compiled_cache.clear()
        log.info(
            "Chat graph cache evicted - preferences",
            paths=sorted(changes.keys()),
        )

    async def _reload_ai_profiles_on_change(
        self,
        workspace_path,
        changes: dict[str, tuple[Any, Any]],
    ) -> None:
        """Apply AI profile edits (Phase 7b step 5; replaces the tuning-profile reactor).

        Chat graphs are dropped (their key holds the profile's values anyway). The memory service and
        the knowledge subgraph build their graph models once, so they are rebuilt only when an edited
        profile is one a job uses (directly or as a fallback) — an extension's profile edit costs nothing.
        """
        self._compiled_cache.clear()
        touched = {path.split(".")[2] for path in changes if path.count(".") >= 2}
        if not touched & _job_profile_ids(self._current_preferences()):
            log.info("AI profiles changed - chat graph cache cleared", profiles=sorted(touched))
            return
        ok = await self._rebuild_job_models(context="preferences.ai.profiles")
        log.info(
            "AI profiles reloaded - preferences · jobs rebuilt",
            profiles=sorted(touched),
            memory_available=self._memory is not None,
            memory_reloaded=ok,
        )

    async def _reload_background_profile_on_change(
        self,
        workspace_path,
        changes: dict[str, tuple[Any, Any]],
    ) -> None:
        """Rebuild what the background jobs feed after the default profile pick (``llm.background_profile``) changes,
        as an edit of a profile a job uses does."""
        self._compiled_cache.clear()
        old_value, new_value = changes.get("llm.background_profile", (None, None))
        ok = await self._rebuild_job_models(context="preferences.llm.background_profile")
        log.info(
            "Default profile changed - preferences · jobs rebuilt",
            old=old_value,
            new=new_value,
            memory_available=self._memory is not None,
            memory_reloaded=ok,
        )

    async def _rebuild_job_models(self, *, context: str) -> bool:
        """The memory service and the knowledge subgraph, rebuilt: both build their jobs' models once. True when the
        new memory service was attached."""
        ok = await self._attach_new_memory_service(context=context)
        if self._graph is not None:
            self._graph.services.knowledge_subgraph = self._build_knowledge_subgraph()
        return ok

    def _build_knowledge_subgraph(self):
        """Compile the retrieval-only knowledge subgraph from the workspace knowledge service.

        Returns ``None`` when knowledge is unavailable; the chat graph then omits the knowledge
        branch entirely. The subgraph is invoked per chat turn and inherits the chat run's ledger,
        so its ``knowledge/*`` node costs fold into that turn (no separate run).
        """
        # Runtime gate: when the ``knowledge`` feature is disabled, don't wire the
        # retrieval subgraph at all. Returning None makes the chat graph omit the
        # knowledge branch (see nodes/knowledge.py is_active), so there is no per-turn
        # rewrite LLM call and no empty knowledge context block. Mirrors the `devices`
        # runtime gate — the feature flag now controls runtime, not just UI/CLI/API.
        from ..domain.features import feature_active

        if not feature_active("knowledge"):
            return None
        manager = getattr(self._ctx, "knowledge_manager", None)
        service = getattr(manager, "service", None) if manager is not None else None
        if service is None:
            return None
        from hiro_memory.knowledge.agent import KnowledgeAgentGraph
        from hiro_memory.ledger.node_group import LedgerSinkRef

        from ..domain.workspace import workspace_id_for_path
        from ..services.knowledge.graph_wiring import knowledge_graph_config
        from hirocli.runtime.agent_graph.workspace_ledger import workspace_ledger_sink

        try:
            # The subgraph carries its own ledger sink — invoked inside the chat run, its
            # ``knowledge/*`` ledger rows still inherit the active run_id via the LangGraph
            # state, so cost folds into the chat turn (no separate ledger run).
            builder = KnowledgeAgentGraph(
                LedgerSinkRef(ledger_sink=workspace_ledger_sink(self._ctx.workspace_path))
            )
            return builder.build_retrieval(
                knowledge_graph_config(
                    service,
                    self._current_preferences(),
                    self._ctx.workspace_path,
                    workspace_id=workspace_id_for_path(self._ctx.workspace_path),
                )
            )
        except Exception as exc:
            log.warning(
                "⚠️ knowledge subgraph build failed — chat knowledge disabled",
                error=str(exc),
                exc_info=True,
            )
            return None

    async def _reload_knowledge_on_change(
        self,
        workspace_path,
        changes: dict[str, tuple[Any, Any]],
    ) -> None:
        """Rebuild the knowledge subgraph and drop chat graphs after knowledge prefs change."""
        if self._graph is None:
            return
        self._graph.services.knowledge_subgraph = self._build_knowledge_subgraph()
        self._compiled_cache.clear()
        log.info(
            "✅ knowledge subgraph rebuilt — chat graph cache cleared",
            paths=sorted(changes.keys()),
        )


# Deliberate use to silence the unused-import lint while keeping a hook for
# future contextlib-based scoping in ``handle``.
_ = contextlib  # pragma: no cover


@dataclass(frozen=True)
class Written:
    """A message a character wrote outside a turn: its text, the character's name, and the feeling it named beside
    the text (None for none)."""

    text: str
    character: str
    expression: dict[str, Any] | None = None


def _in_worded_form(model: Any) -> tuple[Any, str]:
    """The wording model asked for ``WordedForm`` (structured output, with its profile's backups), and the words that
    give the form in the text where a model's mode can't carry it (JSON mode; "" otherwise)."""
    from ..domain.expression import WordedForm
    from ..domain.model_factory import structured_output_method, with_structured_output_compat
    from ..services.ai_ask.structured import form_of

    form = f"\n\n{form_of(WordedForm)}" if any(structured_output_method(t.model) == "json_mode"
                                               for t in model.tries) else ""
    return model.map(lambda m: with_structured_output_compat(m, WordedForm, include_raw=True)), form


def _worded(result: Any, character: str) -> tuple[str, dict[str, Any] | None, Any]:
    """The message, its feeling and the model's own answer (for its usage), out of a call asked for ``WordedForm``.
    An answer that can't be read as the form raises: the asker sends its plain words, with no feeling."""
    from ..domain.expression import WordedForm, expression_of
    from ..services.ai_ask.structured import parsed

    raw = result.get("raw") if isinstance(result, dict) else result
    try:
        answer = parsed(result, WordedForm)
    except ValueError as exc:
        raise RuntimeError(f"{character}'s wording couldn't be read as a message with its feeling: {exc}") from exc
    return answer.message.strip(), expression_of(answer.feeling, answer.strength, strip=answer.strip,
                                                 action=answer.action, action_when=answer.action_when), raw


def _with_profile_instructions(system_prompt: str, llm_entry: Any) -> str:
    """The character's system prompt + the chat AI profile's extra instructions (Phase 7b step 5)."""
    extra = str(getattr(llm_entry, "instructions", "") or "").strip()
    return f"{system_prompt}\n\n{extra}" if extra else system_prompt


def _job_profile_ids(prefs: Any) -> set[str]:
    """Every AI profile one of Hiro's jobs uses now, its fallbacks included (the default profile's too)."""
    from ..domain.preferences import JOB_PRESETS, fallback_chain
    from ..domain.preferences.jobs import job_profile_ref

    ids: set[str] = set()
    for job in JOB_PRESETS:
        ref = job_profile_ref(prefs, job)
        if ref is not None:
            ids.update(fallback_chain(prefs.ai.profiles, ref))
    return ids


async def _close_memory_service(service: "MemoryService | None", *, wait_s: float | None = None) -> None:
    """Close a memory once its saves end (at most ``wait_s`` seconds; None: as long as they take)."""
    close = getattr(service, "close", None)
    if not callable(close):
        return
    result = close(wait_s=wait_s)
    if inspect.isawaitable(result):
        await result

