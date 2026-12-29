"""Workspace preferences — single source of truth for configurable choices.

``preferences.json`` holds model default selections (canonical catalog ids), the AI profiles Hiro's
own jobs use (``jobs.JOB_PRESETS``), voice/audio, and memory settings. Provider secrets live in the credential
store (the credentials index + OS keyring), not here.

Storage: ``<workspace>/preferences.json`` — Pydantic model serialised to JSON.

The per-section models were split into sibling ``models_*`` modules for readability; this module
defines the root ``WorkspacePreferences`` and re-exports every section symbol (see ``__all__``) so
``from ...preferences.models import X`` and the package ``import *`` keep resolving exactly as before.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

from .defaults import (
    ImageProfile,
    default_image_profiles,
    iter_profile_refs,
    pref_field,
    seed_default_profiles,
)
from .fallbacks import MAX_FALLBACKS, fallback_chain
from .jobs import JOB_PRESETS, JobPreset
from .models_ai import (
    AI_LOCAL_SERVER_KINDS,
    AI_PLAN_PROVIDERS,
    AiPreferences,
    AiProfile,
    LocalServerSettings,
    check_ai_model_id,
)
from .models_channels import ChannelsPreferences
from .models_features import FeaturesPreferences
from .models_initiation import InitiationPreferences
from .models_chat import DEFAULT_MAX_HISTORY_MESSAGES, ChatPreferences
from .models_limits import LimitsPreferences
from .models_logs import LogsPreferences
from .models_reminders import RemindersPreferences
from .models_graph import (
    GraphObservability,
    GraphPreferences,
    GraphViewPreferences,
    KNOWLEDGE_GRAPH_EPISODE_SCOPES,
    KnowledgeGraphBackend,
    KnowledgeGraphEntityOntology,
    KnowledgeGraphRerankerPreferences,
    KnowledgeGraphSearchRecipe,
    KnowledgeGraphSearchScope,
    KnowledgeGraphTemporalDefault,
)
from .models_knowledge import (
    DEFAULT_KNOWLEDGE_EMBEDDING_MODEL,
    KnowledgeAnsweringPreferences,
    KnowledgeChunkingMarkdownPreferences,
    KnowledgeChunkingPreferences,
    KnowledgePreferences,
    KnowledgeRerankerPreferences,
    KnowledgeRetrievalPreferences,
    KnowledgeRewritePreferences,
)
from .models_decision import DecisionPreferences, DecisionProfile
from .models_feelings import FeelingsPreferences
from .models_listen import ListenPreferences, ListenProfile
from .models_llm import LLMPreferences
from .models_search import (
    LOCAL_EMBEDDER_PREFIX,
    RERANK_DEVICES,
    SEARCH_PROFILE_ID,
    EmbeddingPreferences,
    EmbeddingProfile,
    RerankPreferences,
    RerankProfile,
)
from .models_voice import (
    VOICE_PROFILE_ID,
    VOICE_PROMPTS,
    VOICE_PROVIDERS,
    VoicePreferences,
    VoiceProfile,
    check_voice_model_id,
)
from .models_media import (
    MediaPreferences,
    ModalityFlags,
    default_input_modalities,
    default_output_modalities,
)
from .models_memory import (
    MemoryExtractionPreferences,
    MemoryPreferences,
    MemoryRetrievalPreferences,
    MemoryRetrievalRenderPreferences,
    MemorySearchPreferences,
    RetrievalAgentLimits,
)

__all__ = [
    # Embedding and reranker profiles
    "EmbeddingPreferences",
    "EmbeddingProfile",
    "LOCAL_EMBEDDER_PREFIX",
    "RERANK_DEVICES",
    "RerankPreferences",
    "RerankProfile",
    # Decision profiles, and how Hiro's feeling is picked
    "DecisionPreferences",
    "DecisionProfile",
    "FeelingsPreferences",
    "SEARCH_PROFILE_ID",
    # Transcription profiles
    "ListenPreferences",
    "ListenProfile",
    # LLM
    "LLMPreferences",
    # Media
    "ModalityFlags",
    "MediaPreferences",
    "default_input_modalities",
    "default_output_modalities",
    # Memory
    "MemorySearchPreferences",
    "MemoryExtractionPreferences",
    "MemoryRetrievalPreferences",
    "MemoryRetrievalRenderPreferences",
    "MemoryPreferences",
    # Knowledge
    "DEFAULT_KNOWLEDGE_EMBEDDING_MODEL",
    "KnowledgeChunkingMarkdownPreferences",
    "KnowledgeChunkingPreferences",
    "KnowledgeRerankerPreferences",
    "KnowledgeRetrievalPreferences",
    "KnowledgeAnsweringPreferences",
    "KnowledgeRewritePreferences",
    "KnowledgePreferences",
    # Graph
    "KnowledgeGraphBackend",
    "KnowledgeGraphTemporalDefault",
    "KnowledgeGraphSearchRecipe",
    "KnowledgeGraphSearchScope",
    "KNOWLEDGE_GRAPH_EPISODE_SCOPES",
    "KnowledgeGraphEntityOntology",
    "GraphObservability",
    "KnowledgeGraphRerankerPreferences",
    "RetrievalAgentLimits",
    "GraphViewPreferences",
    "GraphPreferences",
    # AI asks (Phase 7a)
    "AI_LOCAL_SERVER_KINDS",
    "VOICE_PROFILE_ID",
    "VOICE_PROMPTS",
    "VOICE_PROVIDERS",
    "VoicePreferences",
    "VoiceProfile",
    "check_voice_model_id",
    "AI_PLAN_PROVIDERS",
    "AiPreferences",
    "AiProfile",
    "MAX_FALLBACKS",
    "LocalServerSettings",
    "fallback_chain",
    "check_ai_model_id",
    # Hiro's jobs (Phase 7b step 5)
    "JOB_PRESETS",
    "JobPreset",
    # Chat
    "DEFAULT_MAX_HISTORY_MESSAGES",
    "ChatPreferences",
    # Channels
    "ChannelsPreferences",
    # Reminders
    "RemindersPreferences",
    # Initiation (Hiro Row 1 - Mind B)
    "InitiationPreferences",
    # Root
    "WorkspacePreferences",
]


# ---------------------------------------------------------------------------
# Top-level model
# ---------------------------------------------------------------------------


class WorkspacePreferences(BaseModel):
    """Root preferences object persisted as preferences.json."""

    # 9 = transcription profiles; 8 = the default profile for background jobs; 7 = every profile has a daily limit; 6 = voices on Gemini; 5 =
    # embedding and reranker profiles; 4 = AI profiles for Hiro's jobs. Older files are converted once on load
    # (``convert_v4`` … ``convert_v9``, ``io.load_preferences``).
    version: int = pref_field(read_only=True, default=9)
    llm: LLMPreferences = Field(default_factory=LLMPreferences)
    media: MediaPreferences = Field(default_factory=MediaPreferences)
    memory: MemoryPreferences = Field(default_factory=MemoryPreferences)
    knowledge: KnowledgePreferences = Field(default_factory=KnowledgePreferences)
    # Shared Graphiti graph engine — used by BOTH knowledge retrieval and agent memory
    # (mem0 → Graphiti, Phase 3b-2). Promoted from ``knowledge.graph`` to top level so it
    # reads as shared, not owned by knowledge. Qdrant knowledge prefs stay under ``knowledge``.
    graph: GraphPreferences = Field(default_factory=GraphPreferences)
    chat: ChatPreferences = Field(default_factory=ChatPreferences)
    # The channel parts: a reply's hand-over limit, and restarting a part that stopped on its own.
    channels: ChannelsPreferences = Field(default_factory=ChannelsPreferences)
    # Each person's reminders: the reminder agent's AI profile and prompt, and how a note is compared.
    reminders: RemindersPreferences = Field(default_factory=RemindersPreferences)
    # Hiro starting a conversation by itself (Hiro Row 1 - Mind B): how often it wakes, the turn's profile and prompt.
    initiation: InitiationPreferences = Field(default_factory=InitiationPreferences)
    # The features the owner switches on or off as a whole (Hiro Row 1 - Mind A review): reminders first.
    features: FeaturesPreferences = Field(default_factory=FeaturesPreferences)
    # The permission gate's limits on what Hiro starts (Hiro Row 1 - Mind A).
    limits: LimitsPreferences = Field(default_factory=LimitsPreferences)
    # The logs: whether the family's words stay in them, and their folder's size limit (Ground B, phase 4).
    logs: LogsPreferences = Field(default_factory=LogsPreferences)
    image_profiles: dict[str, ImageProfile] = pref_field(
        save_skip=True,
        default_factory=default_image_profiles,
    )
    # Phase 7a: AI profiles + which profile each extension use asks. Edited by the Catalog's AI
    # tabs (like image_profiles by the Image Lab), so the Preferences page never sends it.
    ai: AiPreferences = pref_field(
        save_skip=True,
        default_factory=AiPreferences,
    )
    # Phase 7b: voice profiles, which profile each extension speech use speaks with (the Catalog's
    # Profiles tab edits both), and the spoken-clip cache size (Preferences → General → Logs).
    voice: VoicePreferences = Field(default_factory=VoicePreferences)
    # Embedding and reranker profiles, and which profile each extension's searching use asks with (the
    # Catalog's Profiles tab edits them). Hiro's own four searching uses are fields in graph and knowledge.
    embedding: EmbeddingPreferences = Field(default_factory=EmbeddingPreferences)
    rerank: RerankPreferences = Field(default_factory=RerankPreferences)
    # Decision profiles (the Catalog's Profiles tab edits them), and how Hiro's feeling is picked (Hiro Row 1 - Body).
    decision: DecisionPreferences = Field(default_factory=DecisionPreferences)
    feelings: FeelingsPreferences = Field(default_factory=FeelingsPreferences)
    # Transcription profiles (the Catalog's Profiles tab edits them); Hiro listens with ``llm.listen_profile``.
    listen: ListenPreferences = Field(default_factory=ListenPreferences)

    @model_validator(mode="before")
    @classmethod
    def _keep_words_of_a_house(cls, data: object) -> object:
        """A house whose preferences were saved before ``logs`` existed keeps the words in its logs, as it did: the
        owner turns it off (Ground B, phase 4). A saved file always has its ``version``; a new house has no file,
        so it starts with the default, off. Once saved, the file holds the choice."""
        if isinstance(data, dict) and "version" in data and "logs" not in data:
            return {**data, "logs": {"keep_conversation_text": True}}
        return data

    @model_validator(mode="before")
    @classmethod
    def _keep_chat_retrieval_prompts(cls, data: object) -> object:
        """Keep the owner's chat retrieval-agent prompts from a file without ``memory.retrieval.prompts``.

        Such a file holds them under ``graph.eval.retrieval_agent_prompts`` (a section the core does not
        read, ignored like any unknown key). Their own profiles (not the locked built-ins, which the
        library re-seeds) are carried into ``memory.retrieval.prompts`` so the chat recall keeps the
        prompt ``memory.retrieval.active_prompt_id`` points at. Family data: never dropped on load."""
        if not isinstance(data, dict):
            return data
        graph = data.get("graph")
        old_eval = graph.get("eval") if isinstance(graph, dict) else None
        old = old_eval.get("retrieval_agent_prompts") if isinstance(old_eval, dict) else None
        if not isinstance(old, dict):
            return data
        memory = data.get("memory") if isinstance(data.get("memory"), dict) else {}
        retrieval = memory.get("retrieval") if isinstance(memory.get("retrieval"), dict) else {}
        if "prompts" in retrieval:
            return data
        own = {pid: p for pid, p in old.items() if isinstance(p, dict) and not p.get("locked")}
        if not own:
            return data
        return {**data, "memory": {**memory, "retrieval": {**retrieval, "prompts": own}}}

    @model_validator(mode="after")
    def _validate_job_profiles(self) -> "WorkspacePreferences":
        # Phase 7b step 5 (replaces the tuning-profile reference check): every field marked
        # ``ai_profile_ref`` (Hiro's jobs) must name an existing AI profile whose model can be built
        # as a chat model — a plan tool (claude_code:* / codex:*) can't, so a job may not point
        # straight at one (a fallback chain may hold one; it is skipped at build time). Every
        # ``voice_profile_ref`` field must name an existing voice profile. Found by the marker.
        for path, profile_id in iter_profile_refs(self, "ai_profile_ref"):
            if profile_id is None:
                continue
            profile = self.ai.profiles.get(profile_id)
            if profile is None:
                raise ValueError(f"{path} points at an unknown AI profile {profile_id!r}")
            if profile.is_plan:
                raise ValueError(
                    f"{path} can't use AI profile {profile_id!r}: {profile.model} is a plan tool, and "
                    "Hiro's own jobs need an API or local model"
                )
        for path, profile_id in iter_profile_refs(self, "voice_profile_ref"):
            if profile_id is not None and profile_id not in self.voice.profiles:
                raise ValueError(f"{path} points at an unknown voice profile {profile_id!r}")
        for path, profile_id in iter_profile_refs(self, "embedding_profile_ref"):
            if profile_id is not None and profile_id not in self.embedding.profiles:
                raise ValueError(f"{path} points at an unknown embedding profile {profile_id!r}")
        for path, profile_id in iter_profile_refs(self, "rerank_profile_ref"):
            if profile_id is not None and profile_id not in self.rerank.profiles:
                raise ValueError(f"{path} points at an unknown reranker profile {profile_id!r}")
        for path, profile_id in iter_profile_refs(self, "decision_profile_ref"):
            if profile_id is not None and profile_id not in self.decision.profiles:
                raise ValueError(f"{path} points at an unknown decision profile {profile_id!r}")
        for path, profile_id in iter_profile_refs(self, "listen_profile_ref"):
            if profile_id is not None and profile_id not in self.listen.profiles:
                raise ValueError(f"{path} points at an unknown transcription profile {profile_id!r}")
        return self

    @model_validator(mode="after")
    def _validate_image_profiles(self) -> "WorkspacePreferences":
        seed_default_profiles(self.image_profiles, default_image_profiles())
        if self.llm.default_image_profile not in self.image_profiles:
            raise ValueError(
                f"Unknown llm.default_image_profile: {self.llm.default_image_profile}"
            )
        return self
