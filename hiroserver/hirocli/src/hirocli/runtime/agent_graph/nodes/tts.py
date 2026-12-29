"""TTS + finalize node group — speech synthesis branch and terminal lifecycle event.

Split out of the old monolithic ``ConversationNodes`` (review §1.5).

- ``tts_gate`` (router) — decide whether to synthesize speech for the reply
- ``tts`` — synthesize and emit ``tts.completed``

Phase 7b step 5: the voice is a voice profile (``prefs.voice``): the character's voice profiles in
order (the first whose provider is set up), else ``voice.hiro_profile``; none → no voice reply. When it can't speak,
its fallbacks do, in turn. It is spoken by ``services/voice`` (PCM), in pieces made at the same time, and encoded MP3 for the app (iPhones can't play
OGG/Opus). The reply's own feeling goes with the profile's speaking style.
- ``finalize`` — emit the terminal ``graph.run.completed`` / ``graph.run.failed`` event

Grouped together because ``finalize`` runs as the terminal node after either branch
(memory_out → tts → finalize, or media_failed → finalize), so they share an exit-edge
contract: ``finalize`` is the single sink.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from hiro_commons import switchboard
from hiro_commons.log import Logger
from langgraph.types import RetryPolicy, StreamWriter

from ..events import (
    GRAPH_ERROR,
    GRAPH_RUN_COMPLETED,
    GRAPH_RUN_FAILED,
    GRAPH_TTS_COMPLETED,
)
from ..graph_kit import IDENTITY_PEER_KEYS, emit
from hiro_memory.ledger import graph_logged, observe
from ..node_group import NodeGroup
from ..outcomes import NodeOutcome, emit_outcome
from ....domain.preferences import VoiceProfile
from ....domain.preferences.resolvers import ResolvedVoice
from ....services import fakes
from ....services.voice.in_pieces import Said
from ....services.voice.kit import Speech
from ....services.voice.spoken import spoken
from ....services.voice.style import told
from ..state import GraphState
from .tts_support import build_tts_attachment_and_payload

log = Logger.get("AGENT.GRAPH")


def _stand_in() -> ResolvedVoice:
    """The voice of an environment whose voices are a stand-in (``services/fakes.py``)."""
    # Not validated: no catalog holds the stand-in's model
    profile = VoiceProfile.model_construct(label=fakes.PROFILE_NAME, model=f"{fakes.PROVIDER}:{fakes.MODEL}",
                                           voice=fakes.MODEL, style="")
    return ResolvedVoice(profile_id=fakes.PROVIDER, profile=profile, source=fakes.PROVIDER)


def _tone(text: str) -> Said:
    """The stand-in's clip for ``text``: a soft tone about as long as its words, nothing paid (blocking)."""
    pcm, rate, seconds = fakes.tone(text)
    return Said(Speech(pcm, rate, seconds, 0.0, True), [{"text": text, "start_ms": 0, "end_ms": round(seconds * 1000)}])


class TTSNodes(NodeGroup):
    """Speech synthesis + terminal lifecycle — constructed from ``AgentServices`` only."""

    _RETRY_POLICIES = {"tts": RetryPolicy(max_attempts=2)}

    def tts_gate(self, state: GraphState) -> str:
        """Decide whether to enter the TTS branch after the reply completes.

        Kept as an instance method (vs the other routers' ``@staticmethod`` style) because whether a
        voice resolves is a *runtime* check on the live preferences + keys (Phase 7b step 5: a voice
        profile of the character's, else Hiro's own), so it can flip across turns without a rebuild.
        """
        if not state.get("request_voice_reply"):
            return "finalize"
        if not self._said(state):  # nothing to say: no reply, or only a link
            return "finalize"
        # A fix: the chat's voice asked no switch, so an environment with voices on "fake" or "off" still paid for one
        mode = switchboard.mode("voices")
        if mode == switchboard.FAKE:
            return "tts"  # the stand-in needs no voice profile and no key
        if mode != switchboard.REAL:
            log.info("tts — voices are off here: the reply goes with no voice", msg_id=state.get("inbound_id", ""))
            return "finalize"
        if self._voice_for(state.get("character_id", "")) is None:
            return "finalize"
        return "tts"

    def _said(self, state: GraphState) -> str:
        """The reply as it is said aloud, its emoji by the owner's choice."""
        return spoken(state.get("reply_text") or "", self.prefs.current.voice.emoji)

    async def _felt(self, state: GraphState) -> dict[str, Any] | None:
        """The reply's feeling and its action, for its voice; None when the voice goes without. It is read as it was
        kept with the reply; one a decision model picks once the words have gone is waited for, up to its time
        limit."""
        if not state.get("voice_feels"):
            return None
        inbound_id, limit_s = state.get("inbound_id", ""), self.prefs.current.feelings.time_limit_s
        try:
            return await self.services.felt.wait(state.get("reply_id") or "", limit_s)
        except TimeoutError:
            log.info("tts — the reply's feeling isn't there yet: its voice goes without", msg_id=inbound_id,
                     limit_s=limit_s)
        return None

    def _voice_for(self, character_id: str):
        """The voice profile the character speaks with now, or None (no voice reply)."""
        from ....domain.character import load_character_from_disk
        from ....domain.preferences import resolve_character_voice

        prefs = self.prefs.current
        try:
            voice_ids = load_character_from_disk(self.services.workspace_path, character_id).voice_profiles
        except FileNotFoundError:
            voice_ids = []  # the character's gone: Hiro's own voice still speaks
        return resolve_character_voice(
            voice_ids,
            prefs,
            self.services.workspace_path,
            credential_store=self.services.credentials,
        )

    def _resolve_voice(self, state: GraphState, writer: StreamWriter):
        """Resolve the reply's voice profile; return it, or None after observe/emit."""
        inbound_id = state.get("inbound_id", "")
        resolved = self._voice_for(state.get("character_id", ""))
        if resolved is None:
            observe(
                decision=("skipped_no_voice", "voice_unresolved"),
                skipped="voice_unresolved",
                output="audio: skipped voice_unresolved",
            )
            log.warning(
                "⚠️ tts — %s · no_voice_resolved (set a character voice profile or voice.hiro_profile)",
                inbound_id,
            )
            emit(
                writer,
                GRAPH_ERROR,
                {"inbound_id": inbound_id, "node": "tts", "error": "no_voice_resolved"},
            )
            return None
        return resolved

    @graph_logged(captures={"usage", "decision"}, on_error="degrade")
    async def tts_node(self, state: GraphState, writer: StreamWriter) -> dict[str, Any]:
        """Synthesize speech for ``reply_text`` and emit ``tts.completed``.

        Audio bytes are passed through the event payload as base64 (the same wire shape
        ``message.voiced`` already used today). The persistence subscriber on the
        CommManager side writes the attachment row and the media file from the event.
        """
        # A fix: the reply went as written, and one with a web address in it came back with sentences said twice
        text = self._said(state)
        inbound_id = state.get("inbound_id", "")
        observe(input=f"text: {text}" if text else "text: <empty>")
        if not text:
            observe(
                decision=("skipped_no_text", "empty"),
                skipped="empty",
                output="audio: skipped empty",
            )
            return {}

        from ....services.ai_ask.gate import Payer
        from ....services.voice import audio, first_to_speak, in_pieces

        # A tone when voices are a stand-in here, whatever voice the character has
        fake = switchboard.mode("voices") == switchboard.FAKE
        resolved = _stand_in() if fake else self._resolve_voice(state, writer)
        if resolved is None:
            return {}
        profile, profile_id = resolved.profile, resolved.profile_id
        t0 = time.perf_counter()
        try:
            if fake:
                said = await asyncio.to_thread(_tone, text)
            else:
                expression = await self._felt(state)
                profile_id, profile, said = await first_to_speak(
                    {**self.prefs.current.voice.profiles, profile_id: profile}, profile_id,
                    lambda pid, voice: in_pieces.say(
                        self.services.workspace_path,
                        # Each voice is told the reply's feeling in its own prompt
                        voice.model_copy(update={"prompt": told(voice, expression)}), text,
                        # Through the AI gate: counted as the turn's voice reply under its voice profile.
                        Payer("voice_replies", "voice", pid, voice.label)))
            speech = said.speech
            mp3 = await asyncio.to_thread(audio.to_mp3, speech.pcm, speech.rate)
        except Exception as exc:
            observe(fail={"code": "tts_failed", "message": str(exc)})
            log.error(
                "❌ tts — %s · %s · %s", inbound_id, profile.label, profile.model, error=str(exc), exc_info=True
            )
            emit(
                writer,
                GRAPH_ERROR,
                {"inbound_id": inbound_id, "node": "tts", "error": str(exc)},
            )
            return {}

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        log.info(
            "✅ tts — %s · %s · pieces=%d · bytes=%d · model=%s",
            inbound_id,
            profile.label,
            len(said.pieces),
            len(mp3),
            profile.model,
            elapsed_ms=elapsed_ms,
            voice_profile=profile_id,
        )

        built = build_tts_attachment_and_payload(
            mp3,
            speech,
            profile,
            text,
            reply_id=state.get("reply_id") or "",
            pieces=said.pieces,
        )
        provider = profile.provider
        usage_counts = built.usage_counts
        emit_outcome(
            writer,
            state,
            NodeOutcome(
                usage={
                    "provider": provider,
                    "model": profile.model_name,
                    "input_tokens": usage_counts["input_tokens"],
                    "tts_chars": usage_counts["tts_chars"],
                    "tts_text_tokens": usage_counts["tts_text_tokens"],
                    "tts_audio_tokens": usage_counts["tts_audio_tokens"],
                    "tts_audio_seconds": usage_counts["tts_audio_seconds"],
                },
                decision=("voiced", provider),
                output=(
                    f"audio: {len(mp3)} bytes · duration: {built.payload['duration_ms']}ms"
                    f" · voice: {profile.voice} ({profile_id})"
                ),
                event=(GRAPH_TTS_COMPLETED, built.payload),
                event_identity_keys=IDENTITY_PEER_KEYS,
            ),
        )
        return {"reply_audio": built.attachment}

    @graph_logged(captures={"decision"}, on_error="raise")
    async def finalize_node(self, state: GraphState, writer: StreamWriter) -> dict[str, Any]:
        """Emit the terminal graph-run lifecycle event.

        The aggregate agent status is about the whole graph run, not a node like
        ``memory_out``. No answer at all (no words, and no emoji alone) is the first-pass fatal condition;
        everything after an answer (for example TTS) is degradable.
        """
        reply_id = state.get("reply_id") or ""
        reply_text = state.get("reply_text") or ""
        emoji = state.get("emoji_alone") or ""
        observe(input=f"reply_id: {reply_id or '<empty>'} · reply: {reply_text or emoji}")
        if (reply_text and reply_id) or emoji:
            emit_outcome(
                writer,
                state,
                NodeOutcome(
                    decision=("completed", "ok"),
                    output="run: completed",
                    event=(GRAPH_RUN_COMPLETED, {"reply_id": reply_id, **({"emoji": emoji} if emoji else {})}),
                    event_identity_keys=IDENTITY_PEER_KEYS,
                ),
            )
            return {}

        emit_outcome(
            writer,
            state,
            NodeOutcome(
                fail={
                    "code": "reply_generation_failed",
                    "message": "reply generation failed",
                    "decision": "failed",
                },
                event=(
                    GRAPH_RUN_FAILED,
                    {
                        "code": "reply_generation_failed",
                        "message": "I couldn't finish generating a reply.",
                        "node": "finalize",
                    },
                ),
                event_identity_keys=IDENTITY_PEER_KEYS,
            ),
        )
        return {}
