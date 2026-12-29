"""ChatAgentGraph — thin builder composing cohesive node groups into Hiro's turns.

A turn has one graph per way in, each built from the same nodes: the reply to a person's message (``build``) and
the initiation turn, Hiro's own wake (``build_initiation``, Hiro Row 1 - Mind B). The reasoning they share
(``context_build → compose_context → call_model ↔ tools``) is wired once, by ``_wire_reasoning``. A step that
differs for one way in takes the difference as an input (the tools a turn is offered, the blocks its way in adds),
never as a fork in another graph.

The reply's flow is:

    ingest → dispatch_media (Send fan-out) → stt | vision | (none)
           → gather → input_gate
                       ├── trim_history → {memory_recall ∥ knowledge_retrieve?}
                       │      → context_build → compose_context → call_model
                       │      → tools (loop; at the cap → last_answer)
                       │      → memory_out ─┬─ tts? → finalize → END
                       │                    └─ memory_ingest → END
                       └── media_failed → tts? → finalize → END
           gather → react → END   (Hiro's reaction to the person's words, beside the turn)

``memory_out`` finalizes the reply text/id and emits ``reply.completed``; from it two
independent branches fan out and run in parallel — the reply path (``tts? → finalize``)
and the long-term-memory write (``memory_ingest``) — so the voice/text reply is NOT held
up by the (slow) Graphiti ingest. They rejoin only at graph end (``memory_ingest → END``,
kept off ``finalize`` so the tts-skip edge can't double-fire the join).

Groups (review §1.5):

- ``MediaNodes`` — ingest, stt, vision, gather, media_failed (audio/image intake)
- ``ContextNodes`` — trim_history, context_build, compose_context
- ``MemoryNodes`` — memory_recall, memory_out, memory_ingest
- ``KnowledgeFanoutNodes`` — knowledge_retrieve + knowledge_fanout router
- ``LLMNodes`` — call_model, tools, last_answer + should_continue / after_tools routers
- ``TTSNodes`` — tts, finalize + tts_gate router

``trim_history`` runs once, then memory and (optionally) knowledge retrieval run in
parallel off the same trimmed window and join at ``context_build``. The knowledge branch
is added only when a retrieval subgraph is wired (gated by ``KnowledgeFanoutNodes.is_active``).

``input_gate`` short-circuits the LLM hop when ``gather`` produced no ``user_text``
(e.g. audio-only inbound where STT errored). Without this, ``call_model`` would be
invoked against the prior message history with no new turn appended and burn the full
context for nothing — see ``media_failed_node`` for the canned-reply emission.

The initiation turn's flow is:

    wake_in → context_build → compose_context → call_model
            → tools (loop; at the cap → last_answer) → decide → END

Nobody wrote, so it has no intake and no search (there is no message to search with), and it ends in a decision,
not a reply: nothing is said, spoken or written to memory here. It has its own prompt (``wake_prompt.py``): a system
message and one user message, built by ``wake_in`` and ``compose_context``, with the conversation as a transcript
inside it, so it reads no history as live turns (no ``trim_history``) and ``context_build`` has no person's words to
add. What the decision becomes is the wake's (``services/initiation/wakes.py``). Its groups: ``InitiationNodes``
(wake_in, decide), ``ContextNodes``, ``LLMNodes``.
"""

from __future__ import annotations

from hiro_memory.ledger.node_group import mount as _mount
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import RetryPolicy

from .config import ChatGraphConfig
from .node_group import NodeGroup
from .nodes.context import ContextNodes
from .nodes.initiation import InitiationNodes
from .nodes.knowledge import KnowledgeFanoutNodes
from .nodes.llm import ANSWERED, LLMNodes
from .nodes.media import MediaNodes
from .nodes.memory import MemoryNodes
from .nodes.reaction import ReactionNodes
from .nodes.tts import TTSNodes
from .services import AgentServices
from .state import GraphState


def collected_retry_policies(*groups: NodeGroup) -> dict[str, RetryPolicy]:
    """Merged retry-policy view across groups — kept as a single map for test/debug use."""
    merged: dict[str, RetryPolicy] = {}
    for group in groups:
        for label, policy in group._RETRY_POLICIES.items():
            merged[label] = policy
    return merged


def _wire_reasoning(b: StateGraph, llm: LLMNodes, *, answered: str) -> None:
    """Wire the reasoning every turn shares, one wiring for every graph: ``context_build → compose_context →
    call_model``, the loop of tools with its last answer at the cap, then on to ``answered``, the graph's own step
    once the model has answered."""
    b.add_edge("context_build", "compose_context")
    b.add_edge("compose_context", "call_model")
    if llm.is_active("tools"):
        b.add_conditional_edges("call_model", llm.should_continue, {"tools": "tools", ANSWERED: answered})
        # At the turn's cap of tool rounds (chat.max_tool_rounds) the model answers once more, without tools.
        b.add_conditional_edges("tools", llm.after_tools, ["call_model", "last_answer"])
        b.add_edge("last_answer", answered)
    else:
        b.add_edge("call_model", answered)


class ChatAgentGraph:
    """Builder of Hiro's turns from cohesive node groups: the reply and the initiation turn (see module docstring)."""

    def __init__(self, services: AgentServices) -> None:
        self.services = services

    def build(self, config: ChatGraphConfig) -> CompiledStateGraph:
        media = MediaNodes(self.services)
        context = ContextNodes(self.services)
        memory = MemoryNodes(self.services)
        knowledge = KnowledgeFanoutNodes(self.services)
        llm = LLMNodes(self.services, config)
        tts = TTSNodes(self.services)
        reaction = ReactionNodes(self.services)
        b = StateGraph(GraphState)

        for group in (media, context, memory, knowledge, llm, tts, reaction):
            _mount(b, group)

        # Feature gates come from the owning node group via ``is_active`` — single source
        # of truth for both registration (above, via ``registered_nodes``) and edge wiring.
        knowledge_on = knowledge.is_active("knowledge_retrieve")

        b.add_edge(START, "ingest")
        b.add_conditional_edges("ingest", media.dispatch_media, ["stt", "vision", "gather"])
        b.add_edge("stt", "gather")
        b.add_edge("vision", "gather")
        b.add_conditional_edges("gather", media.input_gate, ["trim_history", "media_failed"])
        # Hiro's reaction to the person's words, on a branch of its own beside the turn (Hiro Row 1 - Body): it ends
        # at END, as memory_ingest does. The node only starts it (after_turn.py): the graph moves in steps, so a node
        # that waited for the pick held back the recall, one step later
        b.add_edge("gather", "react")
        b.add_edge("react", END)
        if knowledge_on:
            b.add_conditional_edges(
                "trim_history",
                knowledge.knowledge_fanout,
                ["memory_recall", "knowledge_retrieve"],
            )
            b.add_edge("knowledge_retrieve", "context_build")
        else:
            b.add_edge("trim_history", "memory_recall")
        b.add_edge("memory_recall", "context_build")
        _wire_reasoning(b, llm, answered="memory_out")

        # From memory_out, two independent branches fan out and run in parallel:
        #  (1) the reply path — tts? → finalize (voice/text delivery + run-completed)
        #  (2) the long-term memory write — memory_ingest
        # so the reply is not blocked by the (slow) Graphiti ingest. memory_ingest
        # rejoins at END (NOT finalize): routing it to finalize would let the
        # tts-skip edge (memory_out → finalize) and memory_ingest → finalize both
        # trigger finalize in a text-only run, double-executing it.
        b.add_conditional_edges("memory_out", tts.tts_gate, ["tts", "finalize"])
        b.add_edge("memory_out", "memory_ingest")
        b.add_conditional_edges("media_failed", tts.tts_gate, ["tts", "finalize"])
        b.add_edge("tts", "finalize")
        b.add_edge("memory_ingest", END)
        b.add_edge("finalize", END)

        return b.compile(checkpointer=self.services.checkpointer)

    def build_initiation(self, config: ChatGraphConfig) -> CompiledStateGraph:
        """The initiation turn: the wake's way in, the reply's own reasoning, and a decision at the end.

        ``config.tools`` holds the one tool the turn may use (reading a skill), or none. Compiled with no
        checkpointer: the turn is scratch, and what it decides is kept by the wake."""
        wake = InitiationNodes(self.services)
        # The wake's own prompt: no search step, none of the reply's blocks, and its context sent as its one user
        # message; what it showed of the person and the skills is kept in the state, for the wake's record
        context = ContextNodes(self.services, wake=True)
        llm = LLMNodes(self.services, config)
        b = StateGraph(GraphState)

        for group in (wake, context, llm):
            _mount(b, group)

        b.add_edge(START, "wake_in")
        # Its history is a transcript inside its message (``wake_in``), never live turns: no trim_history
        b.add_edge("wake_in", "context_build")
        _wire_reasoning(b, llm, answered="decide")
        b.add_edge("decide", END)

        return b.compile()
