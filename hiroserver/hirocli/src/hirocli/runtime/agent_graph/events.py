"""Graph events — explicit domain events emitted by nodes via ``StreamWriter``.

Subscribers (CommManager-side) react to these to produce wire envelopes
(``message.received``, ``message.transcribed``, text reply, ``message.voiced``)
and to perform persistence + user-message-mirror side effects.

The event name is the routing key; the payload is a small dict describing the
hop. Keep payloads small and reference-only — never embed audio bytes here.
"""

from __future__ import annotations

from typing import Any, TypedDict

# ---------------------------------------------------------------------------
# Event names
# ---------------------------------------------------------------------------

GRAPH_INGEST_COMPLETED = "graph.ingest.completed"
GRAPH_STT_COMPLETED = "graph.stt.completed"
GRAPH_VISION_COMPLETED = "graph.vision.completed"
GRAPH_LLM_USAGE = "graph.llm.usage"
# The model's answer was empty and it, or a backup, is asked again: the chat page says so beside the typing dots
GRAPH_LLM_TRYING_AGAIN = "graph.llm.trying_again"
GRAPH_TOOL_COMPLETED = "graph.tool.completed"
GRAPH_MEMORY_RETRIEVED = "graph.memory.retrieved"
GRAPH_MEMORY_STORED = "graph.memory.stored"
GRAPH_REPLY_COMPLETED = "graph.reply.completed"
# Hiro answered with an emoji on the person's message, and no words
GRAPH_EMOJI_ONLY = "graph.reply.emoji_only"
GRAPH_TTS_COMPLETED = "graph.tts.completed"
GRAPH_RUN_COMPLETED = "graph.run.completed"
GRAPH_RUN_FAILED = "graph.run.failed"
GRAPH_ERROR = "graph.error"
# Hiro's reaction to the person's message, picked while it thinks (Hiro Row 1 - Body, phase 10; nodes/reaction.py)
GRAPH_REACTION_COMPLETED = "graph.reaction.completed"


# ---------------------------------------------------------------------------
# Payloads (TypedDicts make the contract obvious to subscribers)
# ---------------------------------------------------------------------------


class IngestCompletedPayload(TypedDict):
    inbound_id: str
    chat_channel_id: int
    audio_count: int
    image_count: int
    text_count: int


class SttCompletedPayload(TypedDict):
    inbound_id: str
    chat_channel_id: int
    item_index: int
    transcript: str


class VisionCompletedPayload(TypedDict):
    inbound_id: str
    chat_channel_id: int
    item_index: int
    description: str


class LlmUsagePayload(TypedDict, total=False):
    inbound_id: str
    chat_channel_id: int
    model_id: str
    call_index: int
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cached_input_tokens: int
    cache_write_5m_tokens: int
    cache_write_1h_tokens: int
    reasoning_tokens: int
    estimated_input_tokens: int
    usage_available: bool


class LlmTryingAgainPayload(TypedDict):
    inbound_id: str
    chat_channel_id: int


class ToolCompletedPayload(TypedDict):
    inbound_id: str
    chat_channel_id: int
    tool_call_id: str
    tool_name: str
    status: str
    elapsed_ms: int
    error: str | None
    args: str
    result: str | None


class MemoryRetrievedPayload(TypedDict):
    inbound_id: str
    chat_channel_id: int
    character_id: str
    count: int
    elapsed_ms: int


class MemoryStoredPayload(TypedDict):
    inbound_id: str
    chat_channel_id: int
    character_id: str
    count: int
    elapsed_ms: int


class ReplyCompletedPayload(TypedDict, total=False):
    inbound_id: str
    chat_channel_id: int
    thread_id: str
    reply_text: str
    reply_id: str
    request_voice_reply: bool
    voice_alone: bool
    # The emoji Hiro puts on the person's message, and the few words of an earlier message he quotes; "" for none
    emoji: str
    quote: str
    # Present only when chat.cite_sources is on and the turn used knowledge. Compact
    # source dicts (ref/title/heading_path/source_uri/document_id/score); persisted on the reply.
    knowledge_sources: list[dict[str, Any]]


class EmojiOnlyPayload(TypedDict):
    inbound_id: str
    chat_channel_id: int
    thread_id: str
    emoji: str


class TtsCompletedPayload(TypedDict, total=False):
    inbound_id: str
    chat_channel_id: int
    reply_id: str
    blob_id: str
    media_type: str
    size: int
    duration_ms: int | None
    pieces: list[dict[str, Any]]
    audio_b64: str
    provider: str
    model: str
    voice: str
    input_characters: int
    input_text_tokens: int
    generated_audio_seconds: float
    output_audio_tokens: int
    usage_metadata: dict[str, Any]


class RunCompletedPayload(TypedDict, total=False):
    inbound_id: str
    chat_channel_id: int
    reply_id: str
    emoji: str  # only when the answer was an emoji alone (``reply_id`` is then "")


class RunFailedPayload(TypedDict, total=False):
    inbound_id: str
    chat_channel_id: int
    code: str
    message: str
    node: str


class ErrorPayload(TypedDict):
    inbound_id: str
    node: str
    error: str


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def make_event(name: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Wrap a payload with the routing-key event name for the custom stream."""
    return {"event": name, "payload": payload}
