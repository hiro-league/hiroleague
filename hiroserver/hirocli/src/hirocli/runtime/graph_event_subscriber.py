"""GraphEventSubscriber — bridges agent-graph events to outbound side effects.

Replaces the post-adapt hook chain. Subscribers react to explicit domain
events emitted by graph nodes via ``StreamWriter``; ordering of subscribers
preserves the prior ordering guarantees (persist before mirror, etc.).

Each subscriber is a small async callable. The owner (CommManager) registers
them once and ``dispatch()`` runs them per event in the order they appear in
``_HANDLERS``.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import time
from pathlib import Path
from collections.abc import Mapping
from functools import partial
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from hiro_channel_sdk.constants import (
    AUDIO_WORDS_BESIDE,
    CONTENT_TYPE_AUDIO,
    CONTENT_TYPE_TEXT,
    EVENT_TYPE_MESSAGE_VOICED,
    GATEWAY_MAX_MESSAGE_BYTES,
    MESSAGE_TYPE_EVENT,
)
from hiro_channel_sdk.log_scope_fields import (
    METADATA_LOG_REPLY_TO_MSG_ID,
    METADATA_LOG_TEXT_PREVIEW,
    METADATA_LOG_TRAFFIC_CLASS,
    METADATA_LOG_TRAFFIC_SUBCLASS,
    TRAFFIC_CLASS_OUTBOUND_LIFECYCLE,
    TRAFFIC_CLASS_OUTBOUND_REPLY,
    log_preview_snippet,
    unified_message_text_preview,
)
from hiro_commons.constants.domain import MANDATORY_CHANNEL_NAME
from hiro_channel_sdk.models import (
    ContentItem,
    EventPayload,
    MessageRouting,
    UnifiedMessage,
)
from hiro_commons.llm_usage import (
    gemini_usage_aggregate_fallback,
    modality_token_count,
)
from hiro_commons.log import Logger
from .agent_graph import (
    GRAPH_EMOJI_ONLY,
    GRAPH_ERROR,
    GRAPH_INGEST_COMPLETED,
    GRAPH_LLM_TRYING_AGAIN,
    GRAPH_LLM_USAGE,
    GRAPH_MEMORY_RETRIEVED,
    GRAPH_MEMORY_STORED,
    GRAPH_REACTION_COMPLETED,
    GRAPH_REPLY_COMPLETED,
    GRAPH_RUN_COMPLETED,
    GRAPH_RUN_FAILED,
    GRAPH_STT_COMPLETED,
    GRAPH_TOOL_COMPLETED,
    GRAPH_TTS_COMPLETED,
    GRAPH_VISION_COMPLETED,
)
from ..domain import message_marks, reply_delivery
from ..domain.expression import EXPRESSION_KEY, NOT_SHOWN_KEY, REACTION_KEY, WHY_LATE, why_not
from ..services import fakes
from ..services.voice.spoken import link_lines
from .comm_log import LOG_OUT, REPLY_TO_PEER_KEY, comm_extras, comm_peer_label
from .emojis import HirosEmoji
from .envelope_factory import EnvelopeFactory

if TYPE_CHECKING:
    from .server_context import ServerContext
    from .agent_graph.felt import FeltReplies
    from .speak import Spoken

log = Logger.get("GRAPH_SUB")

# A spoken reply's audio rides inside its frame up to this size; the rest of the frame (ids, metadata, the gateway's
# own field) fits in the margin.
VOICED_INLINE_MAX_BYTES = GATEWAY_MAX_MESSAGE_BYTES - 256 * 1024


# Per-event handler signature. ``inbound`` is the original UnifiedMessage that
# triggered the graph run (subscribers need it to preserve routing/metadata
# when building outbound envelopes). ``payload`` is the graph event payload.
EmitOutbound = Callable[[UnifiedMessage], Awaitable[None]]
Handler = Callable[
    [UnifiedMessage, dict[str, Any], EmitOutbound],
    Awaitable[None],
]


_FALLBACK_ERROR_BODY = (
    "Sorry, I encountered an error processing your message. Please try again."
)

_CURRENT_STEP_BY_EVENT: dict[str, str | None] = {
    GRAPH_INGEST_COMPLETED: "received",
    GRAPH_STT_COMPLETED: "transcribed",
    GRAPH_VISION_COMPLETED: "image_read",
    GRAPH_LLM_USAGE: "thinking",
    GRAPH_LLM_TRYING_AGAIN: "trying_again",
    GRAPH_TOOL_COMPLETED: "tool_used",
    GRAPH_MEMORY_RETRIEVED: "memory_retrieved",
    GRAPH_MEMORY_STORED: "memory_stored",
    GRAPH_REPLY_COMPLETED: "reply_ready",
    GRAPH_TTS_COMPLETED: "voice_ready",
    GRAPH_RUN_COMPLETED: None,
    GRAPH_RUN_FAILED: None,
    GRAPH_ERROR: "error",
}


class GraphEventSubscriber:
    """Routes graph events to outbound envelopes + storage side effects.

    Owned by ``CommunicationManager``. ``AgentManager`` calls
    :meth:`dispatch` for each event the graph emits.
    """

    def __init__(
        self,
        ctx: "ServerContext",
        emit_outbound: EmitOutbound,
    ) -> None:
        self._ctx = ctx
        self._emit = emit_outbound
        # Hiro's emoji on the message he answers, with its own moment
        self.emoji = HirosEmoji(ctx)
        # Per-inbound state shared across events from the same graph run
        # (e.g. reply_id needed by the voiced subscriber when tts.completed
        # fires after reply.completed). Cleared when the graph finishes.
        self._run_state: dict[str, dict[str, Any]] = {}

        # The inbound row is saved before the message's tick (the inbound pipeline), so it exists before the mirror
        # goes out; ingest marks it as being answered.
        self._handlers: dict[str, list[Handler]] = {
            GRAPH_INGEST_COMPLETED: [
                self._mark_inbound_processing,
                self._mirror_user_message,
            ],
            # Persist transcript BEFORE emitting the live event so that any
            # device that reloads ``messages.history`` immediately after
            # receiving the live ``message.transcribed`` sees the same text.
            GRAPH_STT_COMPLETED: [
                self._persist_transcript,
                self._emit_transcribed,
            ],
            GRAPH_LLM_USAGE: [self._persist_llm_usage],
            GRAPH_TOOL_COMPLETED: [self._persist_tool_completed],
            GRAPH_VISION_COMPLETED: [self._persist_picture],
            GRAPH_REPLY_COMPLETED: [self._say_reply],
            GRAPH_EMOJI_ONLY: [self._put_emoji_alone],
            GRAPH_REACTION_COMPLETED: [self._keep_reaction],
            GRAPH_TTS_COMPLETED: [self._emit_voiced],
            GRAPH_RUN_COMPLETED: [self._persist_run_completed],
            GRAPH_RUN_FAILED: [self._persist_run_failed],
            GRAPH_ERROR: [self._emit_error_fallback],
        }

    # ------------------------------------------------------------------
    # Public surface
    # ------------------------------------------------------------------

    def begin_run(self, inbound: UnifiedMessage, inbound_pk: int | None) -> None:
        """Allocate per-run state, with the inbound message's saved row (None when its save failed). Called by
        ``AgentManager.handle``."""
        run = self._run_state.setdefault(inbound.routing.id, {})
        run["started_perf"] = time.perf_counter()
        if inbound_pk is None:
            return
        # Row PK + the text portion of the body, so the STT subscriber can backfill the transcript without losing
        # any user-typed text.
        run["inbound_msg_pk"] = int(inbound_pk)
        run["inbound_text_body"] = "\n".join(
            item.body for item in inbound.content
            if item.content_type == CONTENT_TYPE_TEXT and item.body
        )

    def tools_of(self, inbound_id: str) -> list[dict[str, Any]]:
        """The run's tool calls as its reply keeps them (name, status, args, result or error), for the Events page;
        read before ``end_run`` drops them."""
        agent = self._run_state.get(inbound_id, {}).get("agent_meta")
        tools = agent.get("tools") if isinstance(agent, dict) else None
        return [dict(t) for t in tools if isinstance(t, dict)] if isinstance(tools, list) else []

    async def end_run(self, inbound_id: str) -> None:
        """Drop per-run state once the graph finishes (success or failure). A reply whose words still wait for a voice
        that never came (the turn was cut off) goes as its words first."""
        try:
            await self.let_words_go(inbound_id)
        except Exception:  # the turn ends all the same; the outbox sends the words at the end of their wait
            log.error("❌ Reply's words not let go — they go later, with the outbox", msg_id=inbound_id, exc_info=True)
        self._run_state.pop(inbound_id, None)

    async def dispatch(
        self,
        inbound: UnifiedMessage,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        """Run all handlers registered for this event, in order."""
        handlers = self._handlers.get(event_name, [])
        inbound_id = str(payload.get("inbound_id") or inbound.routing.id)
        note_event = event_name in _CURRENT_STEP_BY_EVENT
        if note_event:
            self._note_agent_event(inbound_id, event_name)
        if not handlers:
            if note_event:
                await self._patch_agent_metadata(inbound_id)
            return
        for handler in handlers:
            try:
                await handler(inbound, payload, self._emit)
            except Exception as exc:
                log.error(
                    "❌ subscriber %s — %s · failed",
                    handler.__name__, event_name,
                    error=str(exc), exc_info=True,
                )
        if note_event:
            await self._patch_agent_metadata(inbound_id)

    # ------------------------------------------------------------------
    # Handlers — keep tight, push complex work into domain modules.
    # ------------------------------------------------------------------

    def _agent_meta(self, inbound_id: str) -> dict[str, Any]:
        run = self._run_state.setdefault(inbound_id, {})
        agent = run.get("agent_meta")
        if not isinstance(agent, dict):
            agent = {
                "status": "processing",
                "usage_total": {},
                "tools": [],
            }
            run["agent_meta"] = agent
        return agent

    def _note_agent_event(self, inbound_id: str, event_name: str) -> None:
        agent = self._agent_meta(inbound_id)
        agent["last_event"] = event_name
        agent["current_step"] = _CURRENT_STEP_BY_EVENT.get(event_name)

    async def _patch_agent_metadata(self, inbound_id: str) -> None:
        run = self._run_state.get(inbound_id, {})
        agent = run.get("agent_meta")
        if not isinstance(agent, dict):
            return
        try:
            from ..domain.message_store import patch_message_metadata

            for key in ("inbound_msg_pk", "reply_pk"):
                msg_pk = run.get(key)
                if isinstance(msg_pk, int):
                    await patch_message_metadata(
                        self._ctx.workspace_path,
                        msg_pk,
                        {"agent": agent},
                    )
        except Exception as exc:
            log.warning(
                "âš ï¸ agent metadata patch failed (non-fatal)",
                error=str(exc),
            )

    async def _mark_inbound_processing(
        self,
        inbound: UnifiedMessage,
        payload: dict[str, Any],
        emit: EmitOutbound,
    ) -> None:
        """The saved inbound row says its turn has started: status, character and model."""
        inbound_id = str(payload.get("inbound_id") or inbound.routing.id)
        agent = self._agent_meta(inbound_id)
        agent["status"] = "processing"
        agent["character_id"] = str(payload.get("character_id") or "")
        agent["model_id"] = str(payload.get("model_id") or "")
        await self._patch_agent_metadata(inbound_id)

    async def _mirror_user_message(
        self,
        inbound: UnifiedMessage,
        payload: dict[str, Any],
        emit: EmitOutbound,
    ) -> None:
        """Re-broadcast the inbound user message so all paired devices see it."""
        if inbound.routing.direction != "inbound":
            return
        # The mirror is a devices fan-out: sibling devices see the row live, and
        # the gateway excludes the origin device so it isn't echoed its own text.
        # External channels (e.g. whatsapp) have no such exclusion, so mirroring
        # there sends the user's own message straight back to them — skip it.
        if inbound.routing.channel != MANDATORY_CHANNEL_NAME:
            return
        mirror = EnvelopeFactory.user_message_mirror(inbound)
        await emit(mirror)
        log.info(
            f"{LOG_OUT} mirror — {comm_peer_label(mirror, self._ctx)}",
            **comm_extras(mirror, origin_msg_id=inbound.routing.id),
        )

    async def _persist_transcript(
        self,
        inbound: UnifiedMessage,
        payload: dict[str, Any],
        emit: EmitOutbound,
    ) -> None:
        """Backfill the persisted message body + attachment transcript metadata.

        The inbound row is saved before the message's tick, before STT, so the saved row
        has an empty body for audio-only messages. Once STT completes for a
        slot, we update both the attachment row's metadata and the message
        body so that any client reloading via ``messages.history`` (notably
        the admin UI, which has no live event channel) sees the transcript.
        """
        transcript = str(payload.get("transcript", ""))
        if not transcript:
            return
        item_index = payload.get("item_index")
        if not isinstance(item_index, int):
            return
        run = self._run_state.get(payload.get("inbound_id", ""), {})
        msg_pk = run.get("inbound_msg_pk")
        if not isinstance(msg_pk, int):
            return
        try:
            from ..domain.message_attachments import (
                list_attachments_for_message,
                update_attachment_metadata,
            )
            from ..domain.message_store import update_message_body

            await asyncio.to_thread(
                update_attachment_metadata,
                self._ctx.workspace_path,
                message_pk=msg_pk,
                slot_index=int(item_index),
                metadata_patch={"transcript": transcript},
            )
            attachments = await asyncio.to_thread(
                list_attachments_for_message,
                self._ctx.workspace_path,
                msg_pk,
            )
            transcript_parts: list[str] = []
            for att in sorted(attachments, key=lambda a: int(a["slot_index"])):
                meta = att.get("metadata") or {}
                t = meta.get("transcript") if isinstance(meta, dict) else None
                if isinstance(t, str) and t:
                    transcript_parts.append(t)
            text_body = run.get("inbound_text_body") or ""
            new_body = "\n".join(p for p in [text_body, *transcript_parts] if p)
            await update_message_body(self._ctx.workspace_path, msg_pk, new_body)
        except Exception as exc:
            log.warning(
                "⚠️ persist_transcript failed (non-fatal) — %s",
                comm_peer_label(inbound, self._ctx),
                error=str(exc),
            )

    async def _emit_transcribed(
        self,
        inbound: UnifiedMessage,
        payload: dict[str, Any],
        emit: EmitOutbound,
    ) -> None:
        """Forward each STT result as a ``message.transcribed`` event."""
        transcript = str(payload.get("transcript", ""))
        if not transcript.strip():
            log.warning(
                "⚠️ transcribed — %s · empty (silence?)",
                comm_peer_label(inbound, self._ctx),
            )
        event = EnvelopeFactory.transcript_event(inbound, transcript)
        await emit(event)
        log.info(
            f"{LOG_OUT} transcribed — {comm_peer_label(event, self._ctx)}",
            **comm_extras(event, ref_msg_id=inbound.routing.id),
        )

    async def _persist_llm_usage(
        self,
        inbound: UnifiedMessage,
        payload: dict[str, Any],
        emit: EmitOutbound,
    ) -> None:
        """Accumulate LLM token usage into the run's compact metadata."""
        inbound_id = str(payload.get("inbound_id") or inbound.routing.id)
        agent = self._agent_meta(inbound_id)
        if not payload.get("usage_available"):
            return
        totals = agent.setdefault("usage_total", {})
        if not isinstance(totals, dict):
            totals = {}
            agent["usage_total"] = totals
        for key in (
            "input_tokens",
            "output_tokens",
            "total_tokens",
            "cached_input_tokens",
            "cache_write_5m_tokens",
            "cache_write_1h_tokens",
            "reasoning_tokens",
        ):
            value = payload.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                existing = totals.get(key)
                totals[key] = (existing if isinstance(existing, int) else 0) + value
        self._accumulate_llm_cost(inbound_id, payload)
        await self._patch_agent_metadata(inbound_id)

    def _accumulate_llm_cost(self, inbound_id: str, payload: dict[str, Any]) -> None:
        """Accumulate catalog-backed LLM cost in run state, not message metadata."""
        run = self._run_state.setdefault(inbound_id, {})
        agent = self._agent_meta(inbound_id)
        model_id = str(payload.get("model_id") or agent.get("model_id") or "")
        try:
            from ..domain.model_catalog import get_model_catalog

            estimate = get_model_catalog().estimate_token_usage_cost(
                model_id=model_id,
                input_tokens=_int_payload(payload, "input_tokens"),
                output_tokens=_int_payload(payload, "output_tokens"),
                cached_input_tokens=_int_payload(payload, "cached_input_tokens"),
                cache_write_5m_tokens=_int_payload(payload, "cache_write_5m_tokens"),
                cache_write_1h_tokens=_int_payload(payload, "cache_write_1h_tokens"),
            )
        except Exception as exc:
            log.warning(
                "cost estimate failed (non-fatal)",
                model_id=model_id,
                error=str(exc),
            )
            estimate = None

        run["cost_seen"] = True
        if estimate is None:
            run["cost_pricing_available"] = False
            run.setdefault("cost_unavailable_reason", "cost_estimate_failed")
            return
        run["cost_currency"] = estimate.currency
        if estimate.pricing_available:
            current = run.get("cost_estimated_total")
            run["cost_estimated_total"] = (
                current if isinstance(current, (int, float)) else 0.0
            ) + estimate.estimated_total
            if "cost_pricing_available" not in run:
                run["cost_pricing_available"] = True
            return
        run["cost_pricing_available"] = False
        if estimate.reason:
            run.setdefault("cost_unavailable_reason", estimate.reason)

    def _accumulate_tts_cost(self, inbound_id: str, payload: dict[str, Any]) -> None:
        """Add supported TTS cost to the same per-run estimate as LLM cost."""
        run = self._run_state.setdefault(inbound_id, {})
        provider = str(payload.get("provider") or "")
        if provider == fakes.PROVIDER:
            return  # a test environment's stand-in: nothing was paid
        model_id = str(payload.get("model") or "")
        usage_metadata = payload.get("usage_metadata")
        if not isinstance(usage_metadata, dict):
            usage_metadata = {}

        payload_input_text_tokens = _int_payload(payload, "input_text_tokens")
        payload_output_audio_tokens = _int_payload(payload, "output_audio_tokens")
        input_text_tokens = payload_input_text_tokens
        output_audio_tokens = payload_output_audio_tokens
        # Phase 7b step 5: voice replies come from services/voice, which reports the tokens in the
        # payload and sends no usage_metadata — re-read Gemini's metadata only when there is some.
        if provider.lower() in {"gemini", "google"} and usage_metadata:
            input_text_tokens = modality_token_count(
                usage_metadata,
                detail_keys=("promptTokensDetails", "prompt_tokens_details"),
                modality="TEXT",
            )
            output_audio_tokens = modality_token_count(
                usage_metadata,
                detail_keys=("candidatesTokensDetails", "candidates_tokens_details"),
                modality="AUDIO",
            )
            # google-genai payloads sometimes expose *Details as Mapping rows / non-list
            # sequences; modality extraction can still yield 0 while aggregate counts match.
            input_text_tokens, output_audio_tokens = gemini_usage_aggregate_fallback(
                usage_metadata,
                input_text_tokens=input_text_tokens,
                output_audio_tokens=output_audio_tokens,
            )

        generated_audio_seconds = _float_payload(payload, "generated_audio_seconds")
        if generated_audio_seconds <= 0:
            duration_ms = _float_payload(payload, "duration_ms")
            if duration_ms > 0:
                generated_audio_seconds = duration_ms / 1000

        try:
            from ..domain.model_catalog import get_model_catalog

            estimate = get_model_catalog().estimate_tts_usage_cost(
                provider_id=provider,
                model_id=model_id,
                input_characters=_int_payload(payload, "input_characters"),
                input_text_tokens=input_text_tokens,
                generated_audio_seconds=generated_audio_seconds,
                output_audio_tokens=output_audio_tokens,
            )
        except Exception as exc:
            log.warning(
                "tts cost estimate failed (non-fatal)",
                provider=provider,
                model_id=model_id,
                error=str(exc),
            )
            return

        if not estimate.pricing_available:
            log.warning(
                "tts cost skipped",
                provider=provider,
                model_id=model_id,
                reason=estimate.reason or "pricing_unavailable",
            )
            return

        run["cost_seen"] = True
        run["cost_currency"] = estimate.currency
        current = run.get("cost_estimated_total")
        run["cost_estimated_total"] = (
            current if isinstance(current, (int, float)) else 0.0
        ) + estimate.estimated_total
        if "cost_pricing_available" not in run:
            run["cost_pricing_available"] = True

    async def _persist_tool_completed(
        self,
        inbound: UnifiedMessage,
        payload: dict[str, Any],
        emit: EmitOutbound,
    ) -> None:
        """Append or update one compact tool-call record."""
        inbound_id = str(payload.get("inbound_id") or inbound.routing.id)
        agent = self._agent_meta(inbound_id)
        tools = agent.setdefault("tools", [])
        if not isinstance(tools, list):
            tools = []
            agent["tools"] = tools

        tool_call_id = str(payload.get("tool_call_id") or "")
        entry = {
            "id": tool_call_id,
            "name": str(payload.get("tool_name") or ""),
            "status": str(payload.get("status") or "completed"),
            "elapsed_ms": int(payload.get("elapsed_ms") or 0),
        }
        args = payload.get("args")
        if isinstance(args, str) and args.strip():
            entry["args"] = args[:2000]
        result = payload.get("result")
        if isinstance(result, str) and result:
            entry["result"] = result[:4000]
        # What the tool gave beside its answer (ToolAnswer): what later turns read of the call, what it reads again
        entry.update({key: payload[key] for key in ("later", "kept") if payload.get(key)})
        error = payload.get("error")
        if isinstance(error, str) and error:
            entry["error"] = error[:500]

        for idx, existing in enumerate(tools):
            if isinstance(existing, dict) and existing.get("id") == tool_call_id:
                tools[idx] = entry
                break
        else:
            tools.append(entry)
        await self._patch_agent_metadata(inbound_id)

    async def _persist_picture(
        self,
        inbound: UnifiedMessage,
        payload: dict[str, Any],
        emit: EmitOutbound,
    ) -> None:
        """A picture's description, kept on the person's message (Ground B, phase 8): the next turns' history reads
        it from the chat (``agent_graph/chat_history.py``), as a voice note's transcript is its body."""
        from ..domain.message_store import patch_message_metadata
        from .agent_graph.chat_history import PICTURES_KEY

        description = str(payload.get("description") or "").strip()
        inbound_id = str(payload.get("inbound_id") or inbound.routing.id)
        run = self._run_state.setdefault(inbound_id, {})
        msg_pk = run.get("inbound_msg_pk")
        if not description or not isinstance(msg_pk, int):
            return
        pictures = run.setdefault("pictures", [])
        pictures.append(description)
        try:
            await patch_message_metadata(self._ctx.workspace_path, msg_pk, {PICTURES_KEY: list(pictures)})
        except Exception:
            log.error("❌ A picture's description not kept on its message — the next turns won't see it",
                      msg_id=inbound_id, exc_info=True)

    async def _keep_reaction(
        self,
        inbound: UnifiedMessage,
        payload: dict[str, Any],
        emit: EmitOutbound,
    ) -> None:
        """Write Hiro's reaction on the person's message, under its own key (Hiro Row 1 - Body, phase 10): the chat
        page reads it at its next poll, while Hiro still thinks; and beside it, why each part that doesn't show doesn't
        (phase 12). One that comes once the reply is out, or the turn has ended (it is picked beside the turn), never
        shows, so it is kept as a reason only: the face and the actions' count don't take it for one that played. No
        frame carries it. A message whose save failed has no row, and its reaction is dropped."""
        reaction, reasons = payload.get("reaction"), dict(payload.get("not_shown") or {})
        run = self._run_state.get(str(payload.get("inbound_id") or inbound.routing.id))
        msg_pk = payload.get("inbound_msg_pk")  # the message's row, from the turn: its own state may have gone
        if not isinstance(msg_pk, int):
            return
        if isinstance(reaction, dict) and (run is None or isinstance(run.get("reply_pk"), int)):
            if reaction.get("feeling"):
                reasons["feeling"] = why_not(WHY_LATE, name=reaction["feeling"])
            if reaction.get("action"):
                reasons["action"] = why_not(WHY_LATE, name=reaction["action"]["name"])
            reaction = None
        patch = {key: value for key, value in ((REACTION_KEY, reaction), (NOT_SHOWN_KEY, reasons)) if value}
        if not patch:
            return
        from ..domain.message_store import patch_message_metadata

        await patch_message_metadata(self._ctx.workspace_path, msg_pk, patch)

    def _felt(self) -> FeltReplies | None:
        """Where the voice step reads what Hiro feels in a turn; None before the agent runs."""
        agent = getattr(self._ctx, "agent_manager", None)
        return agent.felt if agent is not None else None

    async def _put_emoji_alone(
        self,
        inbound: UnifiedMessage,
        payload: dict[str, Any],
        emit: EmitOutbound,
    ) -> None:
        """An answer that is an emoji alone. The turn's end, which follows, marks the message as answered."""
        inbound_id = str(payload.get("inbound_id") or inbound.routing.id)
        row_id = self._run_state.get(inbound_id, {}).get("inbound_msg_pk")
        await self.emoji.alone(inbound, row_id, str(payload.get("emoji") or ""))

    async def _say_reply(
        self,
        inbound: UnifiedMessage,
        payload: dict[str, Any],
        emit: EmitOutbound,
    ) -> None:
        """Hiro's reply and, beside it, his emoji on the message it answers."""
        emoji = str(payload.get("emoji") or "")
        if not emoji:
            await self._say_words(inbound, payload, emit)
            return
        inbound_id = str(payload.get("inbound_id") or inbound.routing.id)
        await self.emoji.beside(inbound, self._run_state.get(inbound_id, {}).get("inbound_msg_pk"), emoji,
                                spoken=bool(payload.get("request_voice_reply")),
                                say=partial(self._say_words, inbound, payload, emit))

    async def _quoted(self, chat_channel_id: int, inbound: UnifiedMessage, quote: str) -> dict[str, str] | None:
        """The earlier message Hiro quotes in this reply, by the few words of it he gave; None for none, and when it
        can't be told which: the reply goes without a quote."""
        if not quote or not chat_channel_id:
            return None
        try:
            found = await asyncio.to_thread(message_marks.quoted, self._ctx.workspace_path, chat_channel_id,
                                            inbound.routing.id, quote)
        except Exception:
            log.error("❌ The message a reply quotes couldn't be looked for — it goes without its quote",
                      msg_id=inbound.routing.id, exc_info=True)
            return None
        if found is None:
            log.info("A reply's quote names no earlier message, or several — it goes without it",
                     msg_id=inbound.routing.id, chars=len(quote))
            return None
        quoted = message_marks.quote_of(found.message_id, found.by, found.words)
        return {**quoted, "sent_as": found.sent_as} if found.sent_as else quoted

    async def _say_words(
        self,
        inbound: UnifiedMessage,
        payload: dict[str, Any],
        emit: EmitOutbound,
    ) -> None:
        """Hiro's reply, through the one way to speak (Ground B, phase 8): kept waiting on its channel with the run's
        record, then handed to that channel's send line; its row's id is kept for the spoken reply."""
        from .speak import REPLY, Saying, speak

        reply_id = str(payload.get("reply_id") or "")
        reply_text = str(payload.get("reply_text") or "")
        chat_channel_id = int(payload.get("chat_channel_id") or 0)
        if not reply_id or not reply_text:
            return
        inbound_id = str(payload.get("inbound_id") or inbound.routing.id)
        agent = self._agent_meta(inbound_id)
        agent["reply_id"] = reply_id
        # Whether a voice is to come with it: the page shows one being made only then
        agent["speaks"] = bool(payload.get("request_voice_reply"))
        # Knowledge citations (only present when chat.cite_sources is on) ride alongside
        # the agent snapshot so a source-list UI can render them; the [n] in the text maps to ref.
        # The reply names its message (the one way adds ``in_reply_to``): messages that arrive while Hiro answers are
        # saved before this reply, so memory and the next turn's history pair them by it, not by time
        details: dict[str, Any] = {"agent": agent}
        knowledge_sources = payload.get("knowledge_sources")
        if knowledge_sources:
            details["knowledge_sources"] = knowledge_sources
        # The feeling the mind named beside its reply (Row 1 - Body); none for words it didn't write (a time limit)
        expression = payload.get("expression") if isinstance(payload.get("expression"), dict) else None
        spoken = await speak(self._ctx, Saying(kind=REPLY.name, words=reply_text, sending_id=reply_id,
                                               conversation_id=chat_channel_id or None, answers=inbound,
                                               details=details, expression=expression,
                                               by_character=bool(payload.get("written")),
                                               answers_text=str(payload.get("user_text") or ""),
                                               reply_to=await self._quoted(chat_channel_id, inbound,
                                                                           str(payload.get("quote") or "")),
                                               voice_alone=bool(payload.get("voice_alone"))), emit)
        self._feeling_to_the_voice(reply_id, spoken)
        if spoken.held is not None:
            self._run_state.setdefault(inbound_id, {})["words_held"] = spoken.held
            log.info(f"{LOG_OUT} reply waits for its voice — {comm_peer_label(inbound, self._ctx)}",
                     **comm_extras(inbound, in_reply_to=inbound.routing.id))
        log.info(f"{LOG_OUT} reply — {comm_peer_label(inbound, self._ctx)}",
                 **comm_extras(inbound, in_reply_to=inbound.routing.id))
        if spoken.row_id is None:
            return
        # tts subscriber needs reply_pk to attach audio later.
        self._run_state.setdefault(inbound_id, {})["reply_pk"] = spoken.row_id
        await self._patch_agent_metadata(inbound_id)

    def _feeling_to_the_voice(self, reply_id: str, spoken: Spoken) -> None:
        """What the reply expresses, to the voice step that says it: now, or once a decision model picked it."""
        felt = self._felt()
        if felt is None:
            return
        if spoken.feeling is None:
            felt.give(reply_id, spoken.expression)
            return
        # A pick that failed leaves the reply with none, and the voice stops waiting for it
        spoken.feeling.add_done_callback(lambda _done: felt.give(reply_id, spoken.expression))

    async def let_words_go(self, inbound_id: str, voice: ContentItem | None = None) -> None:
        """A reply whose words waited for its voice goes, once: with ``voice`` in their place, or as its words when
        there is none (no voice could be made, or the turn ended first)."""
        held = self._run_state.get(inbound_id, {}).pop("words_held", None)
        if held is None:
            return
        if voice is not None:
            held = held.model_copy(update={"content": [*held.content, voice]})
        else:
            log.info(f"{LOG_OUT} no voice for the reply — its words go · {comm_peer_label(held, self._ctx)}",
                     **comm_extras(held))
        row_id = self._run_state.get(inbound_id, {}).get("reply_pk")
        if isinstance(row_id, int):
            await asyncio.to_thread(reply_delivery.go_now, self._ctx.workspace_path, row_id, held.routing.channel)
        await self._emit(held)

    async def _persist_run_completed(
        self,
        inbound: UnifiedMessage,
        payload: dict[str, Any],
        emit: EmitOutbound,
    ) -> None:
        """Mark the aggregate graph run complete after the finalizer node."""
        inbound_id = str(payload.get("inbound_id") or inbound.routing.id)
        await self.let_words_go(inbound_id)  # still held: no voice came for them
        agent = self._agent_meta(inbound_id)
        agent["status"] = "completed"
        agent["current_step"] = None
        self._set_elapsed_ms(inbound_id)
        reply_id = str(payload.get("reply_id") or "")
        if reply_id:
            agent["reply_id"] = reply_id
        self._finalize_cost_metadata(inbound_id)
        agent.pop("error", None)
        await self._patch_agent_metadata(inbound_id)

    def _set_elapsed_ms(self, inbound_id: str) -> None:
        run = self._run_state.get(inbound_id, {})
        started = run.get("started_perf")
        if not isinstance(started, (int, float)):
            return
        agent = self._agent_meta(inbound_id)
        agent["elapsed_ms"] = max(0, int((time.perf_counter() - started) * 1000))

    def _finalize_cost_metadata(self, inbound_id: str) -> None:
        run = self._run_state.get(inbound_id, {})
        if not run.get("cost_seen"):
            return
        agent = self._agent_meta(inbound_id)
        total = run.get("cost_estimated_total")
        estimated_total = float(total if isinstance(total, (int, float)) else 0.0)
        cost: dict[str, Any] = {
            "currency": str(run.get("cost_currency") or "USD"),
            "estimated_total": round(estimated_total, 12),
            "pricing_available": run.get("cost_pricing_available") is not False,
        }
        reason = run.get("cost_unavailable_reason")
        if cost["pricing_available"] is False and isinstance(reason, str) and reason:
            cost["reason"] = reason
        agent["cost"] = cost

    async def _persist_run_failed(
        self,
        inbound: UnifiedMessage,
        payload: dict[str, Any],
        emit: EmitOutbound,
    ) -> None:
        """Mark the aggregate graph run failed with a short user-friendly hint."""
        inbound_id = str(payload.get("inbound_id") or inbound.routing.id)
        agent = self._agent_meta(inbound_id)
        agent["status"] = "failed"
        agent["current_step"] = None
        self._set_elapsed_ms(inbound_id)
        message = str(payload.get("message") or "I couldn't finish generating a reply.")
        code = str(payload.get("code") or "reply_generation_failed")
        error: dict[str, Any] = {
            "message": message[:500],
            "code": code,
        }
        node = payload.get("node")
        if isinstance(node, str) and node:
            error["node"] = node
        agent["error"] = error
        await self._patch_agent_metadata(inbound_id)

    async def _emit_voiced(
        self,
        inbound: UnifiedMessage,
        payload: dict[str, Any],
        emit: EmitOutbound,
    ) -> None:
        """Persist TTS audio attachment, then emit ``message.voiced`` event."""
        reply_id = str(payload.get("reply_id") or "")
        audio_b64 = str(payload.get("audio_b64") or "")
        media_type = str(payload.get("media_type") or "audio/mpeg")
        size = int(payload.get("size") or 0)
        duration_ms = payload.get("duration_ms")
        if not reply_id or not audio_b64 or size <= 0:
            return

        inbound_id = str(payload.get("inbound_id") or inbound.routing.id)
        self._accumulate_tts_cost(inbound_id, payload)

        run = self._run_state.get(inbound_id, {})
        reply_pk = run.get("reply_pk")

        attachment_data: dict[str, Any] = {}
        if reply_pk is not None:
            attachment_data = await self._save_voice_attachment(
                inbound=inbound,
                reply_id=reply_id,
                reply_pk=int(reply_pk),
                chat_channel_id=int(payload.get("chat_channel_id") or 0),
                audio_b64=audio_b64,
                media_type=media_type,
                duration_ms=duration_ms,
                model=str(payload.get("model") or ""),
                voice=str(payload.get("voice") or ""),
                pieces=payload.get("pieces") or [],
            )

        words_held = run.get("words_held")
        if words_held is not None:
            # The voice goes in the words' place, as the reply itself: its channel answers what came of it
            await self.let_words_go(inbound_id, ContentItem(
                content_type=CONTENT_TYPE_AUDIO, body=audio_b64,
                metadata={"mime_type": media_type, "duration_ms": duration_ms,
                          AUDIO_WORDS_BESIDE: link_lines(words_held.content[0].body)}))
            return

        inline_audio = audio_inside_frame(inbound.routing.channel, audio_b64)
        if not inline_audio:
            log.warning(
                "⚠️ Spoken reply too long to send inside one message — the app fetches its file instead",
                size_mb=round(len(audio_b64) / 1024 / 1024, 1),
                saved=bool(attachment_data.get("blob_id")),
            )
        voiced = _build_voiced_envelope(
            inbound=inbound,
            reply_id=reply_id,
            audio_b64=inline_audio,
            media_type=media_type,
            duration_ms=duration_ms,
            pieces=payload.get("pieces") or [],
            attachment_data=attachment_data,
        )
        await emit(voiced)
        log.info(
            f"{LOG_OUT} voiced — {comm_peer_label(voiced, self._ctx)}",
            **comm_extras(voiced, ref_id=reply_id, mime_type=media_type),
        )

    async def _emit_error_fallback(
        self,
        inbound: UnifiedMessage,
        payload: dict[str, Any],
        emit: EmitOutbound,
    ) -> None:
        """v1 fallback: when the LLM step fails, send a canned text reply once."""
        node = str(payload.get("node") or "")
        # Only LLM-stage failures should produce a user-visible canned reply.
        # STT/vision/tts errors are non-fatal and already logged by their nodes.
        if node not in {"call_model", "memory_out"}:
            return
        run = self._run_state.setdefault(payload.get("inbound_id", ""), {})
        if run.get("error_replied"):
            return
        run["error_replied"] = True
        # Saved as a waiting row, like any reply (Ground B, phase 6): it went out with no row, and was lost offline
        from .never_ran import reply as never_ran_reply

        await never_ran_reply(self._ctx, emit, inbound, _FALLBACK_ERROR_BODY, kind="model_failed")

    # ------------------------------------------------------------------
    # Voice attachment write — mirrors the prior AgentManager._synthesize_and_send
    # ------------------------------------------------------------------

    async def _save_voice_attachment(
        self,
        *,
        inbound: UnifiedMessage,
        reply_id: str,
        reply_pk: int,
        chat_channel_id: int,
        audio_b64: str,
        media_type: str,
        duration_ms: Any,
        model: str,
        voice: str,
        pieces: list[dict[str, Any]],
    ) -> dict[str, Any]:
        try:
            # Ground B: the audio's decode, file write and row went on the core's loop, holding every chat while the
            # disk or the database was busy; they run in a thread, as the message store's writes do
            return await asyncio.to_thread(
                _write_voice_attachment,
                self._ctx.workspace_path,
                inbound_id=inbound.routing.id,
                reply_id=reply_id,
                reply_pk=reply_pk,
                chat_channel_id=chat_channel_id,
                audio_b64=audio_b64,
                media_type=media_type,
                duration_ms=duration_ms,
                model=model,
                voice=voice,
                pieces=pieces,
            )
        except Exception as exc:
            log.error(
                "❌ tts attachment skipped — %s · persistence_failed",
                comm_peer_label(inbound, self._ctx),
                error=str(exc), exc_info=True,
            )
            return {}


def _write_voice_attachment(
    workspace_path: Path,
    *,
    inbound_id: str,
    reply_id: str,
    reply_pk: int,
    chat_channel_id: int,
    audio_b64: str,
    media_type: str,
    duration_ms: Any,
    model: str,
    voice: str,
    pieces: list[dict[str, Any]],
) -> dict[str, Any]:
    """The voice reply's audio file and its attachment row (blocking: run it off the loop)."""
    from ..domain.blob_store import DEFAULT_CHUNK_SIZE, blob_id_for_file, chunk_count_for_size
    from ..domain.data_store import data_dir
    from ..domain.media_store import audio_extension_for_media_type, save_media_file
    from ..domain.message_attachments import attachment_ref, insert_attachment

    audio_bytes = base64.b64decode(audio_b64)
    ext = audio_extension_for_media_type(media_type)
    media_path = save_media_file(workspace_path, chat_channel_id, reply_pk, audio_bytes, ext, slot_index=0)
    abs_path: Path = data_dir(workspace_path) / media_path
    blob_id = blob_id_for_file(abs_path)
    size = abs_path.stat().st_size
    insert_attachment(
        workspace_path,
        message_pk=reply_pk,
        slot_index=0,
        content_type="audio",
        blob_id=blob_id,
        media_type=media_type,
        size=size,
        media_path=media_path,
        filename=abs_path.name,
        duration_ms=int(duration_ms) if isinstance(duration_ms, (int, float)) else None,
        metadata={
            "source": "character_tts",
            "reply_to_message_id": inbound_id,
            "model": model,
            "voice": voice,
            "pieces": pieces,
        },
    )
    return {
        "blob_id": blob_id,
        "ref": attachment_ref(reply_id, 0),
        "size": size,
        "chunk_size": DEFAULT_CHUNK_SIZE,
        "chunk_count": chunk_count_for_size(size, DEFAULT_CHUNK_SIZE),
    }


# ---------------------------------------------------------------------------
# Envelope builders (private to this module — they conserve the prior shapes)
# ---------------------------------------------------------------------------


def _build_reply_envelope(
    inbound: UnifiedMessage,
    body: str,
    reply_id: str,
    expression: Mapping[str, Any] | None = None,
    reply_to: Mapping[str, Any] | None = None,
) -> UnifiedMessage:
    meta = dict(inbound.routing.metadata or {})
    meta.pop(message_marks.REPLY_TO_KEY, None)  # what the person's message quoted; the reply has its own
    if reply_to:
        meta[message_marks.REPLY_TO_KEY] = dict(reply_to)
    if expression:  # the feeling the reply carries (Hiro Row 1 - Body)
        meta[EXPRESSION_KEY] = dict(expression)
    meta[METADATA_LOG_REPLY_TO_MSG_ID] = inbound.routing.id
    if inbound.routing.sender_id:
        meta[REPLY_TO_PEER_KEY] = inbound.routing.sender_id
    user_pv = unified_message_text_preview(inbound)
    if user_pv:
        meta[METADATA_LOG_TEXT_PREVIEW] = user_pv
    meta[METADATA_LOG_TRAFFIC_CLASS] = TRAFFIC_CLASS_OUTBOUND_REPLY
    meta[METADATA_LOG_TRAFFIC_SUBCLASS] = "text"
    routing_kwargs: dict[str, Any] = dict(
        channel=inbound.routing.channel,
        direction="outbound",
        sender_id="server",
        metadata=meta,
    )
    if reply_id:
        routing_kwargs["id"] = reply_id
    return UnifiedMessage(
        routing=MessageRouting(**routing_kwargs),
        content=[ContentItem(content_type="text", body=body)],
    )


def audio_inside_frame(channel: str, audio_b64: str) -> str:
    """The spoken reply's audio to send inside its frame: all of it, or "" when it is too long for the gateway's frame
    limit on the devices channel. Past that limit the whole link to the gateway closed, and every phone lost what was
    on its way (Ground B phase 2); without it inside, the app fetches the saved file by its blob id (files.get, in
    pieces), and the text reply arrives either way. Other channels' links take far more."""
    if channel == MANDATORY_CHANNEL_NAME and len(audio_b64) > VOICED_INLINE_MAX_BYTES:
        return ""
    return audio_b64


def _build_voiced_envelope(
    *,
    inbound: UnifiedMessage,
    reply_id: str,
    audio_b64: str,
    media_type: str,
    duration_ms: Any,
    pieces: list[dict[str, Any]],
    attachment_data: dict[str, Any],
) -> UnifiedMessage:
    meta = dict(inbound.routing.metadata or {})
    meta.pop(message_marks.REPLY_TO_KEY, None)  # the person's message's own
    meta[METADATA_LOG_REPLY_TO_MSG_ID] = inbound.routing.id
    if inbound.routing.sender_id:
        meta[REPLY_TO_PEER_KEY] = inbound.routing.sender_id
    user_pv = unified_message_text_preview(inbound)
    meta[METADATA_LOG_TEXT_PREVIEW] = user_pv if user_pv else log_preview_snippet(reply_id)
    meta[METADATA_LOG_TRAFFIC_CLASS] = TRAFFIC_CLASS_OUTBOUND_LIFECYCLE
    meta[METADATA_LOG_TRAFFIC_SUBCLASS] = EVENT_TYPE_MESSAGE_VOICED
    return UnifiedMessage(
        message_type=MESSAGE_TYPE_EVENT,
        routing=MessageRouting(
            channel=inbound.routing.channel,
            direction="outbound",
            sender_id="server",
            metadata=meta,
        ),
        event=EventPayload(
            type=EVENT_TYPE_MESSAGE_VOICED,
            ref_id=reply_id,
            data={
                # Left out when too long for one frame: the app fetches the saved file by its blob id
                **({"audio": audio_b64} if audio_b64 else {}),
                "mime_type": media_type,
                "duration_ms": duration_ms,
                "pieces": pieces,
                **attachment_data,
            },
        ),
    )


def _int_payload(payload: dict[str, Any], key: str) -> int:
    value = payload.get(key)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return 0
    return 0


def _float_payload(payload: dict[str, Any], key: str) -> float:
    value = payload.get(key)
    if isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return 0.0
    return 0.0


# ``contextlib`` import is retained because this module may grow context
# managers in subsequent passes; flake8 ignores unused imports here, but the
# lint suppression is intentional to keep imports stable.
_ = contextlib  # pragma: no cover
