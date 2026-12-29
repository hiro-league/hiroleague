"""Agent memory settings (``prefs.memory``). Split out of ``models.py`` for readability.

A thin feature layer over the shared Graphiti graph engine (``prefs.graph``): gated by ``enabled``,
with the extraction model / embedder / search coming from the top-level graph preferences.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

# DEFAULT_MEMORY_EXTRACTION_INSTRUCTIONS lives in ``defaults`` alongside PROMPT_DEFAULTS (mirroring
# chat.instructions), so the admin prompt-editor "Restore default" restores it — a memory-scoped
# extraction clause with {user}/{character} placeholders filled at ingest with the real speaker
# names. NOT the shared ``graph.custom_extraction_instructions`` (knowledge) nor
# ``chat.instructions`` (answer-time persona guidance, a different pipeline stage).
from .defaults import (
    DEFAULT_CHAT_RETRIEVAL_AGENT_PROMPT_ID,
    DEFAULT_MEMORY_CHAT_RETRIEVAL_AGENT_PROMPT,
    DEFAULT_MEMORY_EXTRACTION_INSTRUCTIONS,
    DEFAULT_PERSON_MEMORY_PROMPT,
    PromptProfile,
    default_chat_retrieval_prompts,
    pref_field,
    reseed_locked_profiles,
)
from hiro_memory.settings import RetrievalAgentLimits


def default_chat_retrieval_limits() -> RetrievalAgentLimits:
    """Chat retrieval-loop defaults — intentionally leaner than the ``RetrievalAgentLimits`` class
    defaults (fewer agent turns and smaller result counts) so chat recall stays fast and cheap."""
    return RetrievalAgentLimits(
        max_agent_turns=3, limit_default=10, limit_min=5, limit_max=25
    )


class MemorySearchPreferences(BaseModel):
    """Retrieval-time tuning for ``MemoryService.search``."""

    # When false, ``memory_recall`` is skipped — no long-term memory is injected before the reply
    # (independent of extraction). No-op unless ``memory.enabled``.
    enabled: bool = Field(default=True, title="Recall memories before each reply")
    # NOTE: the former ``top_k`` recall-depth knob was removed — chat recall is now the agentic loop,
    # which draws its per-search result count from ``memory.retrieval.limits`` (Num results
    # default/min/max), not a single top-k. ``memory.search.enabled`` is the only search-side knob.


class MemoryExtractionPreferences(BaseModel):
    """Whether — and how — the agent stores new long-term memories after a reply (memory_out)."""

    # When false, ``_store_turn_memory`` is skipped — memory becomes read-only (it stops growing)
    # while search may still inject existing memories. No-op unless ``memory.enabled``.
    enabled: bool = Field(default=True, title="Save memories after each reply")

    # Windowed batch ingestion (docs/memory-eval-vs-chat-parity.md → "Ingestion — implementation
    # design"). Chat accumulates whole exchanges (user turn + agent reply) and ingests them as ONE
    # two-speaker episode instead of one user turn per episode, so the extractor gets both sides as
    # coreference context. The batching controller reads these fresh every turn, so changing them
    # mid-conversation is safe — the ingest watermark stores a position, not N. (P1: fields only;
    # the controller that consumes them lands in P2.)
    # 8: groups of 3, 5 and 8 turns of one real chat answered the same 18 questions from memory, and 8 cost
    # about 40% less per turn than 3.
    window_turns: int = Field(
        default=8,
        ge=1,
        le=50,
        title="Turns per memory batch",
        description=(
            "How many turns (a person's message and Hiro's reply) one memory save waits for and reads. It also "
            "sees about 24 turns before them, only to know who or what they refer to. 1 = save after every "
            "turn."
        ),
    )
    # Guard so a batched episode never trips Graphiti's internal chunker (episode == chunk ==
    # point_id must hold). Mirrors graphiti_core CHUNK_MIN_TOKENS (default 1000); an oversized
    # window sheds turns to fit, a single oversized turn is trimmed. Keep at or below Graphiti's.
    chunk_min_tokens: int = pref_field(
        # Advanced: a Graphiti-chunker guard rail, not a day-to-day knob.
        advanced=True,
        default=1000,
        ge=100,
        le=8000,
        title="Max tokens per memory episode",
        description=(
            "Token budget for a batched memory episode. A window over this sheds turns to fit "
            "(a lone oversized turn is trimmed). Keep at/below Graphiti's chunk threshold so an "
            "episode is never re-split."
        ),
    )
    # Reactive session boundary: if the next message arrives more than this after the last pending
    # turn, the pending turns are flushed as a finished session and a new batch starts. Keeps a
    # window's turns temporally tight so its single reference_time stays representative.
    session_gap_minutes: int = pref_field(
        # Advanced: batching-boundary tuning hidden behind the "show advanced" toggle.
        advanced=True,
        default=120,
        ge=1,
        le=10080,
        title="New-session gap (minutes)",
        description=(
            "If the next message arrives more than this many minutes after the previous one, the "
            "pending turns are ingested as a finished session and a new batch starts."
        ),
    )
    # Backstop: a background sweep flushes a conversation's pending (un-batched) turns after this
    # long idle, so an abandoned conversation's memories still land even if the user never returns.
    idle_flush_hours: int = pref_field(
        # Advanced: background-sweep backstop tuning hidden behind the "show advanced" toggle.
        advanced=True,
        default=12,
        ge=1,
        le=168,
        title="Idle flush (hours)",
        description=(
            "A background sweep ingests a conversation's pending turns after this many hours of "
            "inactivity, so an abandoned conversation's memories still land."
        ),
    )
    # Extraction-time guidance appended to the graph extractor for chat memory only (NOT knowledge
    # documents, and NOT the answer-time chat instructions). Governs WHICH facts enter the
    # graph from a two-speaker window — by default, only the user's.
    instructions: str = pref_field(
        # Advanced: fact-extraction guidance most users leave at the default.
        advanced=True,
        default=DEFAULT_MEMORY_EXTRACTION_INSTRUCTIONS,
        max_length=4000,
        title="Memory extraction instructions",
        description=(
            "Guidance appended to the graph fact-extractor when ingesting chat memory (a two-speaker "
            "window). Default: attribute facts to the user only, treating the assistant's lines as "
            "context. Use {user} / {character} placeholders — they are filled with the actual "
            "speaker names at ingest. Applies to conversation memory only — not knowledge."
        ),
    )


class MemoryRetrievalRenderPreferences(BaseModel):
    """How recalled memory is rendered into the CHAT persona prompt (memory-eval-vs-chat-parity,
    Phase 3): which temporal annotations show + per-kind caps, for the rich `format_recall_context`
    layout. The runtime builds the memory library's ``RecallRenderOptions`` from these."""

    # Temporal annotations per recalled FACT line. Defaults = a single timestamp per fact (event_time
    # on, the rest off).
    show_event_time: bool = Field(default=True, title="Show event_time (valid date)")
    show_expired_at: bool = Field(default=False, title="Show expired_at (invalid date)")
    show_superseded: bool = Field(default=False, title="Show SUPERSEDED flag")
    # Render caps: each kind is score-ranked desc, top-N kept, every element sanitized to one capped
    # line — so a large recalled set doesn't bury the answer-relevant elements or blow the prompt.
    max_elements_per_kind: int = pref_field(
        advanced=True,
        default=15,
        ge=1,
        le=200,
        title="Max elements / kind",
        description="Top-N facts / entities / messages (by retrieval score) kept in the recalled-memory block.",
    )
    max_fact_chars: int = pref_field(
        advanced=True, default=240, ge=40, le=2000, title="Max fact chars", description="Each recalled fact → one sanitized line capped here."
    )
    max_episode_chars: int = pref_field(
        advanced=True, default=300, ge=40, le=2000, title="Max message chars", description="Per-episode/message text cap (one sanitized line)."
    )
    max_summary_chars: int = pref_field(
        advanced=True, default=400, ge=40, le=4000, title="Max entity summary chars", description="Per-entity summary cap (one sanitized line)."
    )


class MemoryRetrievalPreferences(BaseModel):
    """The chat's agentic memory-retrieval loop: its prompt library and the active prompt, its caps,
    its AI profile and how recalled memory is rendered (read by the recall node)."""

    # Named library of retrieval-agent system prompts. The locked ``chat`` profile is code-owned
    # (re-seeded on every load); the owner adds their own beside it.
    prompts: dict[str, PromptProfile] = pref_field(
        write_whole=True,
        default_factory=default_chat_retrieval_prompts,
        title="Retrieval Agent Prompt",
    )
    # Which profile of ``prompts`` the loop uses; unknown or blank falls back to the locked ``chat``.
    active_prompt_id: str = Field(
        default=DEFAULT_CHAT_RETRIEVAL_AGENT_PROMPT_ID,
        title="Active prompt profile",
        description="Which retrieval-agent prompt profile the chat recall loop uses.",
    )
    # The loop's caps (max_agent_turns=3, num-results 5/10/25 by default).
    limits: RetrievalAgentLimits = Field(default_factory=default_chat_retrieval_limits)
    # Phase 7b step 5: the model + tuning profile pair became one AI profile (``jobs`` "memory").
    profile: str | None = pref_field(
        ai_profile_ref=True,
        default=None,
        title="Memory retrieval",
        description=(
            "The AI profile the chat's memory-retrieval loop uses to plan searches and call the "
            "search_memory tool. Empty = the default profile."
        ),
    )
    render: MemoryRetrievalRenderPreferences = Field(
        default_factory=MemoryRetrievalRenderPreferences
    )

    @model_validator(mode="after")
    def _reseed_locked_prompts(self) -> "MemoryRetrievalPreferences":
        """Locked prompt profiles are code-owned: re-seed them from the constants on every load so an
        edit to the built-in prompt reaches existing workspaces, while the owner's profiles stay."""
        self.prompts = reseed_locked_profiles(self.prompts, default_chat_retrieval_prompts())
        return self

    def resolve_prompt(self) -> tuple[str, str]:
        """The active retrieval-agent prompt → ``(id, text)``. A blank or unknown id falls back to the
        locked ``chat`` profile, and blank profile text to the built-in prompt."""
        active = (self.active_prompt_id or "").strip() or DEFAULT_CHAT_RETRIEVAL_AGENT_PROMPT_ID
        profile = self.prompts.get(active)
        if profile is None:
            active = DEFAULT_CHAT_RETRIEVAL_AGENT_PROMPT_ID
            profile = self.prompts.get(active)
        text = ((profile.prompt if profile else "") or "").strip() or DEFAULT_MEMORY_CHAT_RETRIEVAL_AGENT_PROMPT
        return (active, text)


class PersonMemoryPreferences(BaseModel):
    """What Hiro keeps of each person beside the memory graph (Hiro Row 1 - Mind B): the lasting facts it knows
    about them, each under one of its skills, and short-term memory, what is on their mind. Memory extraction writes both after a
    conversation, with its own AI profile and prompt, while ``enabled``: neither needs the memory graph, so long-term
    memory's switch (``memory.enabled``) doesn't reach them."""

    # Off, nothing new is kept; what is kept stays, and Hiro still reads it
    enabled: bool = Field(default=True, title="Remember facts about people")

    profile: str | None = pref_field(
        ai_profile_ref=True,
        default=None,
        title="Memory extraction",
        description=(
            "The AI profile that reads a conversation and keeps what Hiro knows about the person and what is on "
            "their mind. Empty = the default profile."
        ),
    )
    prompt: str = Field(default=DEFAULT_PERSON_MEMORY_PROMPT, title="Memory extraction prompt")
    # Its own pace, beside the long-term write's ``memory.extraction.window_turns``: each is tuned apart
    extraction_turns: int = Field(
        default=8,
        ge=1,
        le=50,
        title="Turns per memory extraction",
        description=(
            "Conversation turns (the person's message and the reply) read in one memory extraction. 1 = after every "
            "turn; higher saves AI calls. A conversation that goes quiet is read whatever it holds."
        ),
    )
    short_term_size: int = Field(
        default=30,
        ge=1,
        le=200,
        title="Short-term memory size",
        description=(
            "The most items on a person's mind Hiro holds at once. Past it, the items the person has not spoken of "
            "for the longest time leave first."
        ),
    )
    # Mind B, phase 10: an item that is over is kept a while to be seen and updated, never read in a turn
    over_kept_days: int = Field(
        default=30,
        ge=1,
        le=365,
        title="Days to keep items that are over",
        description=(
            "How long a short-term item that is over (the person said so, its day passed, or it left when short-term "
            "memory was full) stays on the Memories page before it is removed. Memory extraction reads it, to update it "
            "when the person says more about it; Hiro's replies and first messages never do."
        ),
    )
    new_items_per_run: int = pref_field(
        # Advanced: a guard against one long conversation filling short-term memory
        advanced=True,
        default=5,
        ge=1,
        le=50,
        title="New short-term items per extraction",
        description="The most new items one memory extraction may add; the heaviest are kept.",
    )


class MemoryPreferences(BaseModel):
    """Agent memory settings — a thin feature layer over the shared Graphiti graph engine.

    ``enabled`` is long-term memory's switch (the graph) and nothing else's: what is kept of each person
    (``person``) has its own. The engine (extraction model, embedder, search) comes from
    the top-level ``graph`` preferences, and ``create_memory_service`` degrades to ``None``
    when that engine can't be built. The mem0-legacy model / embedder / reranker fields are
    gone (mem0 → Graphiti, Phase 5)."""

    enabled: bool = Field(default=True, title="Enable long-term memory")
    # A1 fix: the human's name, used as the Graphiti *speaker label* when ingesting the user's
    # turns. Graphiti extracts the speaker (the token before the ":") as the anchor entity, so a
    # real name produces a clean `Misho` Person hub instead of a generic `User` node, and every
    # fact the user states attaches to it. Empty ⇒ falls back to "User" (prior behavior).
    # IMPORTANT: keep this STABLE. Graphiti never auto-renames nodes, so changing it mid-history
    # forks a SECOND hub and fragments the user's memory — set it once, early.
    user_name: str = Field(default="", max_length=120, title="Your name")
    search: MemorySearchPreferences = Field(default_factory=MemorySearchPreferences)
    extraction: MemoryExtractionPreferences = Field(default_factory=MemoryExtractionPreferences)
    retrieval: MemoryRetrievalPreferences = Field(default_factory=MemoryRetrievalPreferences)
    # The facts and short-term memory kept of each person, and the memory extraction that writes them (Hiro Row 1 - Mind B)
    person: PersonMemoryPreferences = Field(default_factory=PersonMemoryPreferences)
