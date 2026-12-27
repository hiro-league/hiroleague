"""GraphState — per-turn state for the agent graph."""

from __future__ import annotations

from typing import Annotated, Any, NotRequired, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

# Runtime import (NOT TYPE_CHECKING): LangGraph calls ``get_type_hints`` on this state
# TypedDict to build its channels, which evaluates the annotation — so ``KnowledgeSource``
# must resolve at runtime even though ``from __future__ import annotations`` is on.
from hiro_memory.knowledge.models import KnowledgeSource

from .cache_marks import Marks


# How a turn's memory search ended when it gave the reply nothing (``GraphState.memory_ended``); "" is a search that
# gave something, one the message didn't need, or memory switched off.
MEMORY_NOTHING_USEFUL = "nothing_useful"
MEMORY_COULD_NOT_RUN = "could_not_run"


class AudioItem(TypedDict):
    """Audio content item carried into the STT fan-out branch only."""

    item_index: int
    body: str
    mime_type: str
    blob_id: str | None
    size: int | None
    duration_ms: int | None


class ImageItem(TypedDict):
    """Image content item carried into the vision fan-out branch only."""

    item_index: int
    body: str
    blob_id: str | None


class SttSend(TypedDict):
    """Sub-state for one parallel STT branch (carried on langgraph.types.Send).

    NOT a checkpoint channel — a per-branch payload. Identity fields are copied in so the
    ledger (``_identity_from_state``) can attribute the branch row to the turn.
    """

    audio_item: AudioItem
    inbound_id: str
    chat_channel_id: int
    character_id: str
    routing_metadata: dict[str, Any]


class VisionSend(TypedDict):
    """Sub-state for one parallel vision branch (see SttSend)."""

    image_item: ImageItem
    inbound_id: str
    chat_channel_id: int
    character_id: str
    routing_metadata: dict[str, Any]


class Transcript(TypedDict):
    """STT result merged back into parent state."""

    item_index: int
    transcript: str
    blob_id: str | None
    mime_type: str
    duration_ms: int | None


class Vision(TypedDict):
    """Vision-model description merged back into parent state."""

    item_index: int
    description: str


class NodeError(TypedDict):
    """Per-node failure surfaced through the error reducer."""

    node: str
    item_index: int | None
    error: str
    words: NotRequired[str]  # an expected refusal's words for the person (an AI limit's)


class ReplyAudio(TypedDict):
    """Reference to TTS-generated audio attached to the reply."""

    blob_id: str
    media_type: str
    size: int
    duration_ms: int | None
    pieces: list[dict[str, Any]]  # where each piece of the text is in the clip: text, start_ms, end_ms
    media_path: str
    audio_b64: str


def append_or_reset(left: list[Any] | None, right: list[Any] | None) -> list[Any]:
    """Reducer for per-turn fan-out scratch that must merge across parallel ``Send`` branches
    *within* a turn but reset *between* turns.

    Plain ``operator.add`` accumulates forever once the durable per-``thread_id`` checkpointer
    persists the channel: stale STT transcripts / vision descriptions from earlier turns then
    leak into every later turn's ``user_text`` (``gather_node`` re-joins them). A ``None`` update
    clears the channel — the turn's entry node (``ingest_node``) emits ``None`` to drop the prior
    turn's checkpointed scratch before this turn's STT / vision branches append their results.
    """
    if right is None:
        return []
    return (left or []) + list(right)


class GraphState(TypedDict, total=False):
    """Single state schema for the chat agent graph.

    Invariants (LangGraph channel semantics — keep this schema **flat**):

    1. **Checkpoint surface = ``messages`` only.** Every other field is per-turn scratch,
       overwritten each turn; its cross-turn value is undefined. The reducer-merged fan-out
       fields hold this only because ``ingest_node`` resets them each turn (see #4) — plain
       ``operator.add`` would let the durable checkpointer accumulate them across turns.
    2. **Reducer fields (``messages``, ``transcripts``, ``visions``, ``errors``) must stay
       top-level** — LangGraph keys reducers on channels; nesting them breaks parallel
       ``Send`` merges (default dict-overwrite loses data or raises ``InvalidUpdateError``).
    4. **Fan-out scratch resets each turn.** ``transcripts`` / ``visions`` / ``errors`` use
       ``append_or_reset`` (merge parallel branches, but a ``None`` clears); ``ingest_node``
       emits ``None`` at turn start so a durable checkpoint never carries them forward.
    3. **Bytes never enter the checkpoint** — audio/image bodies ride ``Send`` sub-states only;
       ``gather_node`` clears ``audio_items`` / ``image_items``.
    """

    # --- Inputs (write-once) ---
    inbound_id: str
    chat_channel_id: int
    thread_id: str
    character_id: str
    data_user_id: int
    model_id: str
    # This reply is said aloud, by how Hiro replies to the person (``domain/reply_ways.py``)
    request_voice_reply: bool
    # Its voice stands for its words (WhatsApp): they wait for it, and go when it can't
    voice_alone: bool
    # Its voice carries its feeling: the character's feelings on, and the owner's switch for a reply's
    voice_feels: bool
    voice_input_allowed: bool
    tools_enabled: bool
    # The tools this turn offers the model: those its person may use (Permissions phase 4)
    tools_offered: list[str]
    # The descriptions built from live state for this turn's tools, by name (App status names the apps connected)
    tool_descriptions: dict[str, str]
    # The lines this turn's tools add to Hiro's instructions (``Tool.in_instructions``): when to reach for them
    tool_lines: list[str]
    # The tools whose results are live (Tool.agent_live): a past turn's result reads as out of date in the history
    live_tools: list[str]
    # The turn's cap on rounds of tools (chat.max_tool_rounds), and the rounds run so far: the agent manager sets
    # both at the turn's start (0 rounds), the tools node counts, after_tools sends the turn to its last answer.
    max_tool_rounds: int
    tool_rounds: int
    # Whether the character's feelings are on (Hiro Row 1 - Body): its last answer then gives a feeling beside its
    # words (a reply's "Output format", a wake's decision), kept with the message
    feelings: bool
    # Whether Hiro reacts to the person's message while it thinks (Hiro Row 1 - Body, phase 10): the character's
    # feelings on, and one of the reaction's switches (nodes/reaction.py)
    reacts: bool

    # --- Fan-out scratch (reducer-merged) ---
    audio_items: list[AudioItem]
    image_items: list[ImageItem]
    text_inputs: list[str]
    # append_or_reset (not operator.add): merge parallel Send branches within a turn but
    # reset between turns. operator.add + the durable checkpointer accumulated these across
    # turns, leaking stale transcripts/visions into later user_text (ingest_node resets them).
    transcripts: Annotated[list[Transcript], append_or_reset]
    visions: Annotated[list[Vision], append_or_reset]
    errors: Annotated[list[NodeError], append_or_reset]

    # --- Retrieval scratch (parallel) ---
    user_text: str | None
    # What memory_recall hands the reply's "Memories retrieved" section, all three written every turn: the items its
    # search judged useful, the search's note on them ("" for none), and how it ended when it gives nothing
    retrieved_memories: list[dict[str, Any]]
    memory_note: str
    memory_ended: str
    knowledge_enabled: bool
    knowledge_context: str | None
    knowledge_sources: list[KnowledgeSource]
    # A reply's context, assembled by compose_context: the sections before the person's message, and those after it
    turn_context: str | None
    turn_context_after: str | None
    # What this turn asks Claude to keep of its prompt for the next call (None: nothing), set by compose_context
    cache_marks: Marks | None
    # The skills in use in this conversation before this turn, by id, in the order read
    # (``services/skills/loaded.py``)
    skills_loaded: list[str]
    # The sections the turn's way in adds to its context, each a ``ContextBlock``'s fields (a wake's instruction, its
    # conversation's status and history); none for a person's message
    way_in_blocks: list[dict[str, Any]]
    # The character's own text on how it starts a conversation ("" for none): the wake's system message carries it
    # (the agent manager builds it), and its record shows it. Set by the wake's run; a reply has none.
    reaching_out: str

    # --- The initiation turn (Mind B: the graph of Hiro's own wake) ---
    # The person the wake is for ("" for the seeded user before its owner talks): the gate's counts of what Hiro
    # started are theirs
    person_id: str
    # What compose_context showed of the person and the skills, kept for the wake's record (never in a reply)
    turn_shown: dict[str, Any]
    # What the wake's way in read of the conversation, for the wake's record: Hiro's last starts, the last messages
    way_in_shown: dict[str, Any]
    # The turn's decision as its last step read it (``nodes/initiation.py`` ``Decision``, with the skill it read)
    decision: dict[str, Any]

    # --- Reply / voice ---
    messages: Annotated[list[BaseMessage], add_messages]
    reply_text: str | None
    # Set by memory_out_node; consumed by tts_node to address the persisted reply row.
    reply_id: str | None
    # The emoji Hiro answered with when it stands alone: a turn with no words that is complete
    emoji_alone: str | None
    reply_audio: ReplyAudio | None

    # --- Bookkeeping ---
    routing_metadata: dict[str, Any]
    inbound_envelope: dict[str, Any]
