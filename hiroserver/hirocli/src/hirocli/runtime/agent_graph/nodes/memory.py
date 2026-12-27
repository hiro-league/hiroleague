"""Memory node group — Graphiti recall (search) and conversation-turn ingest (out).

Split out of the old monolithic ``ConversationNodes`` (review §1.5).

- ``memory_recall`` — Graphiti recall before context assembly
- ``memory_out`` — emit ``reply.completed`` and ingest the user turn

Both nodes are external-call boundaries (Graphiti API), so both carry retry policies
(see ``_RETRY_POLICIES`` below). ``memory_recall`` runs in parallel with the knowledge
fan-out off ``trim_history``; ``memory_out`` runs after ``call_model``/tools.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

from hiro_commons import tasks
from hiro_commons.log import Logger
from langgraph.types import RetryPolicy, StreamWriter

from ....domain.expression import Answer, read_answer
from ....domain.memory import resolve_memory_user_id, speaker_name
from ....services.ai_ask.backups import off_the_clock
from ..events import (
    GRAPH_EMOJI_ONLY,
    GRAPH_ERROR,
    GRAPH_MEMORY_RETRIEVED,
    GRAPH_MEMORY_STORED,
    GRAPH_REPLY_COMPLETED,
)
from ..after_turn import after_turn
from ..context_assembly import now_line
from ..graph_kit import IDENTITY_PEER_KEYS, emit
from hiro_memory.replies import normalize_reply_content
from hiro_memory.ledger import current_entry, graph_logged, observe, record_child, substep_scope
from ..node_group import NodeGroup
from ..outcomes import NodeOutcome, emit_outcome
from ..state import MEMORY_COULD_NOT_RUN, MEMORY_NOTHING_USEFUL, GraphState
from .context import house_now

log = Logger.get("AGENT.GRAPH")


def _serialize_knowledge_sources(sources: list[Any]) -> list[dict[str, Any]]:
    """Compact, JSON-safe view of KnowledgeSource for the reply event + persisted metadata.

    Carries just what a source-list UI needs; the bracket [n] in the reply text maps to ``ref``.
    Lives here (not in ``knowledge.py``) because the only caller is ``memory_out``'s reply event.
    """
    out: list[dict[str, Any]] = []
    for source in sources:
        out.append(
            {
                "ref": getattr(source, "ref", None),
                "title": getattr(source, "title", ""),
                "heading_path": getattr(source, "heading_path", None),
                "source_uri": getattr(source, "source_uri", ""),
                "document_id": getattr(source, "document_id", ""),
                "score": getattr(source, "score", None),
            }
        )
    return out


def _no_stream(_chunk: Any) -> None:
    """The stream writer of work that outlives its run: nobody reads its events."""


def _handed(rows: list[dict[str, Any]] | None = None, *, note: str = "", ended: str = "") -> dict[str, Any]:
    """What a turn's memory search hands its reply. Every way out of the node writes all of it, so a turn never reads
    what an earlier one left in the state."""
    return {"retrieved_memories": rows or [], "memory_note": note, "memory_ended": ended}


def _search_errored(transcript: list[dict[str, Any]]) -> bool:
    """Whether part of the search didn't run: one of its searches failed, or the search tool never got through. A
    call refused and then put right isn't one. Pure."""
    ran = [row for row in transcript if row.get("event") == "sub_result"]
    return any(row.get("error") for row in ran) or (
        not ran and any(row.get("event") == "tool_error" for row in transcript))


class MemoryNodes(NodeGroup):
    """Memory recall + ingest — constructed from ``AgentServices`` only."""

    _RETRY_POLICIES = {
        "memory_recall": RetryPolicy(max_attempts=2),
        "memory_out": RetryPolicy(max_attempts=2),
        "memory_ingest": RetryPolicy(max_attempts=2),
    }

    def _recall_model_cache(self):
        """The shared, cross-turn recall-model cache (C2), lazily created on ``AgentServices``.

        Lives on ``services`` (a long-lived singleton) so it survives across turns and is shared by
        every compiled chat graph — the recall model is independent of the chat model/character.
        """
        from ....services.memory.models import MemoryRetrievalModelCache

        cache = self.services.memory_retrieval_models
        if cache is None:
            cache = MemoryRetrievalModelCache()
            self.services.memory_retrieval_models = cache
        return cache

    @graph_logged(captures={"usage", "decision"}, on_error="degrade")
    async def memory_recall_node(self, state: GraphState, writer: StreamWriter) -> dict[str, Any]:
        """Agentic memory recall (the Graphiti retrieval loop) before context assembly.

        Runs the shared, history-aware, abstain-allowed loop (``MemoryRetriever`` over
        ``memory.retrieval.*`` config), which ends by naming the items the reply needs. The reply gets those
        items and the search's note on them, or, with none, how the search ended (``memory_ended``): it found
        nothing useful, it couldn't run, or no search was needed. When the search's last answer can't be read, the
        reply gets everything found. Runs after ``trim_history``, and
        reads the reply's whole history.
        """
        text = state.get("user_text") or ""
        observe(input=f"q: {text[:160]}" if text.strip() else "q: <empty>")

        if not text.strip():
            observe(decision=("empty", "no_query"), output="results: 0; no_query")
            return _handed()

        memory_prefs = self.prefs.memory()
        if not bool(getattr(memory_prefs, "enabled", False)):
            observe(decision=("empty", "disabled"), output="results: 0; disabled")
            return _handed()
        # Independent per-direction toggle: skip retrieval when memory search is off.
        if not bool(getattr(getattr(memory_prefs, "search", None), "enabled", True)):
            observe(decision=("empty", "search_disabled"), output="results: 0; search disabled")
            return _handed()

        prefs = self.prefs.current
        if prefs is None:
            observe(decision=("empty", "no_prefs"), output="results: 0; prefs unavailable")
            return _handed()

        memory = self.services.memory
        if memory is None:
            # Switched on, but it couldn't be built (no model or embedding profile yet): its build logged why
            observe(decision=("empty", "unavailable"), output="results: 0; memory unavailable")
            return _handed(ended=MEMORY_COULD_NOT_RUN)

        # Lazy imports keep the retrieval-loop deps off this module's base import path.
        from ....domain.preferences import resolve_chat_retrieval_agent_prompt
        from hiro_memory.conversation.agent import (
            MemoryRetriever,
            accumulated_item_to_recall_row,
            present_accumulator,
        )
        from hiro_memory.conversation.agent.agent_trace import (
            build_recall_ledger_substeps,
            format_recall_items_preview,
            summarize_agent_transcript,
            write_agent_recall_result,
            write_agent_retrieval_trace,
        )

        # Under `trace`, attribute the loop's LLM cost PER TURN (priced sub-rows) instead of one
        # aggregate on this node, and persist the loop sidecars. `per_step_usage` follows this flag so
        # the parent node doesn't ALSO carry the tokens (double-count) — see run_retrieval.
        trace_on = getattr(prefs.graph, "observability", "ledger") == "trace"

        # Chat retrieval config (memory.retrieval.*, Phase 1): caps + prompt + model.
        limits = prefs.memory.retrieval.limits
        _prompt_id, prompt_text = resolve_chat_retrieval_agent_prompt(prefs)
        # C2: the recall model is cached across turns (rebuilt only when its spec changes) instead of
        # reconstructing the provider client every message — see MemoryRetrievalModelCache.
        # Off the loop: the walk reads AI usage for a profile's limits, and a rebuild sets a provider client up.
        model, model_id = await asyncio.to_thread(
            self._recall_model_cache().get,
            prefs,
            self.services.workspace_path,
            credential_store=self.services.credentials,
        )
        if model is None:
            observe(decision=("empty", "no_model"), output="results: 0; no retrieval model")
            return _handed(ended=MEMORY_COULD_NOT_RUN)

        # Database reads: off the loop (Ground B)
        memory_user_id = await asyncio.to_thread(
            resolve_memory_user_id,
            data_user_id=state.get("data_user_id"),
            workspace_path=self.services.workspace_path,
        )
        # Identities → the loop phrases queries with the real names (memory anchors facts to the
        # speaker's real name, so "{user}'s wife" hits far better than "the user's wife"). Same
        # resolution ingest uses (memory.user_name A1 anchor + the character display name); the
        # assistant is marked as the AI in the prompt to avoid same-name collisions.
        from ....domain.character import get_character_name

        # The turn's own person (Permissions phase 3): the owner keeps the preference, anyone else their own name
        user_name = await asyncio.to_thread(
            speaker_name,
            self.services.workspace_path,
            memory_user_id,
            (getattr(memory_prefs, "user_name", "") or "").strip(),
        )
        agent_name = await asyncio.to_thread(get_character_name, self.services.workspace_path,
                                             state.get("character_id", ""))
        # History = the prior turns, the same ones the reply reads. They keep their first message while the person keeps
        # writing (chat_history.growing_window), so the provider can reuse the last search's prompt: cutting them to
        # the latest few here changed that first message every turn. The current user turn isn't in ``messages`` yet
        # (it's ``user_text``, appended later by context_build) — so this is exactly the anaphora context the loop's
        # turn 1 resolves against.
        history = list(state.get("messages") or [])

        t0 = time.perf_counter()
        try:
            result = await MemoryRetriever.retrieve(
                text,
                memory=memory,
                limits=limits,
                prompt_text=prompt_text,
                model=model,
                model_id=model_id,
                user_id=memory_user_id,
                character_id=state.get("character_id", ""),
                history=history,
                allow_abstain=True,
                user_name=user_name,
                agent_name=agent_name,
                per_step_usage=trace_on,
                pick_useful=True,
                now_line=now_line(house_now()),
            )
        except Exception as exc:
            observe(
                fail={"code": "memory_recall_failed", "message": str(exc), "decision": "failed"}
            )
            log.warning(
                "❌ memory_recall — loop failed · %s",
                state.get("inbound_id", "?"),
                error=str(exc),
                exc_info=True,
            )
            return _handed(ended=MEMORY_COULD_NOT_RUN)

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        found = present_accumulator(result.accumulator)
        rows = [accumulated_item_to_recall_row(item) for item in result.useful_items(found)]
        note = result.note if rows else ""
        n = len(rows)

        # G3: persist the loop transcript sidecar (turns/sub-queries) AND the companion with the rows
        # and the note the reply is handed — trace tier only, best-effort. The companion feeds Graph Runs' recall
        # detail dialog: its Overview + Facts/Entities/Episodes tables (with counts).
        if trace_on:
            entry = current_entry.get()
            if entry is not None:
                # File writes: off the loop (Ground B)
                if result.transcript:
                    await asyncio.to_thread(
                        write_agent_retrieval_trace,
                        self.services.workspace_path,
                        run_id=str(entry.run_id),
                        slot=str(entry.step_index),
                        events=result.transcript,
                    )
                await asyncio.to_thread(
                    write_agent_recall_result,
                    self.services.workspace_path,
                    run_id=str(entry.run_id),
                    slot=str(entry.step_index),
                    recalled=rows,
                    answer=note,
                )
                # Per-turn / per-search sub-nodes (4.1, 4.2 …) under this memory_recall step: one
                # priced memory/recall_turn per LLM turn + one memory/search per sub-query, so the
                # loop's internals are inspectable in the Graph-Runs node table (not only the
                # trajectory dialog). Pure over the transcript; children carry the per-turn cost
                # (parent carries none — per_step_usage above).
                for spec in build_recall_ledger_substeps(result.transcript, model_id=model_id):
                    record_child(**spec)

        # G2: decision distinguishes recalled / abstained (the loop chose NOT to search) / errored / nothing useful
        # — so "why no memory this turn" is answerable in Graph Runs (observability by design).
        # decision_detail carries the STATS (useful/found/turns/searches; "all" when the search's last answer couldn't be
        # read); output_preview carries the REAL recalled facts (numbered, scored) — the useful content, not counts.
        summary = summarize_agent_transcript(result.transcript)
        stats = f"{len(found)}found/{summary.agent_turns}turns/{summary.searches}searches"
        ended = ""
        if n:
            picked = "all" if result.useful is None else f"{n}useful"
            decision = ("retrieved", f"{picked}/{stats}")
            preview = format_recall_items_preview(rows, max_items=5)
        elif _search_errored(result.transcript):
            # An error never reads as "nothing found": what failed may have held the answer
            ended = MEMORY_COULD_NOT_RUN
            decision = ("empty", f"{result.error_count}errors")
            preview = f"recall emptied by {result.error_count} search error(s)"
        elif summary.searches == 0:
            decision = ("abstained", "no_recall_needed")
            preview = "abstained — no memory needed this turn"
        else:
            ended = MEMORY_NOTHING_USEFUL
            decision = ("empty", f"0useful/{stats}")
            preview = f"nothing useful among {len(found)} found" if found else "nothing found"
        log.info(
            "✅ memory_recall — %s · useful=%d of %d found · searches=%d · note=%s",
            state.get("inbound_id", "?"),
            n,
            len(found),
            summary.searches,
            "yes" if note else "no",
            elapsed_ms=elapsed_ms,
        )
        emit_outcome(
            writer,
            state,
            NodeOutcome(
                decision=decision,
                output=preview,
                event=(GRAPH_MEMORY_RETRIEVED, {"count": n, "elapsed_ms": elapsed_ms}),
            ),
        )
        return _handed(rows, note=note, ended=ended)

    @graph_logged(captures={"usage", "decision"}, on_error="raise")
    async def memory_out_node(self, state: GraphState, writer: StreamWriter) -> dict[str, Any]:
        """Finalize the reply text and emit ``reply.completed``.

        Surfaces the normalized reply text + a ``reply_id`` and announces them to
        subscribers. Long-term memory ingestion is intentionally NOT done here —
        it's split into the sibling ``memory_ingest`` node so the reply/TTS path
        does not wait on the (slow) Graphiti write (see chat.py graph wiring).

        An answer that is an emoji alone has no reply to announce: it is ``GRAPH_EMOJI_ONLY``, and the turn is
        complete with it.
        """
        msgs = state.get("messages", []) or []
        answer = self._read_answer(normalize_reply_content(msgs[-1].content), state) if msgs else Answer()
        reply_text = answer.words

        observe(input=f"user: {state.get('user_text') or ''} · assistant: {reply_text or answer.emoji}")

        if answer.emoji and not reply_text:
            log.info("✅ reply — an emoji alone", inbound_id=state.get("inbound_id", ""))
            emit_outcome(writer, state, NodeOutcome(
                event=(GRAPH_EMOJI_ONLY, {"thread_id": state.get("thread_id", ""), "emoji": answer.emoji}),
                event_identity_keys=IDENTITY_PEER_KEYS))
            return {"reply_text": None, "emoji_alone": answer.emoji}

        if not reply_text:
            observe(output="error: empty_reply")
            log.warning(
                "⚠️ memory_out — empty reply · %s",
                state.get("inbound_id", "?"),
            )
            emit(
                writer,
                GRAPH_ERROR,
                {
                    "inbound_id": state.get("inbound_id", ""),
                    "node": "memory_out",
                    "error": "empty_reply",
                },
            )
            return {"reply_text": None}

        reply_id = f"reply-{uuid.uuid4()}"
        log.info(
            "✅ reply — %s · len=%d",
            state.get("inbound_id", "?"),
            len(reply_text),
        )
        emit_outcome(
            writer,
            state,
            NodeOutcome(
                event=(
                    GRAPH_REPLY_COMPLETED,
                    {
                        "thread_id": state.get("thread_id", ""),
                        "reply_text": reply_text,
                        "reply_id": reply_id,
                        "emoji": answer.emoji,
                        "quote": answer.quote,
                        "expression": answer.expression if state.get("feelings") else None,
                        # The character wrote these words, read with the person's message (a decision model may
                        # pick their feeling, Row 1 - Body phase 5)
                        "written": True,
                        "user_text": str(state.get("user_text") or ""),
                        "request_voice_reply": bool(state.get("request_voice_reply", False)),
                        "voice_alone": bool(state.get("voice_alone", False)),
                        "knowledge_sources": self._reply_knowledge_sources(state),
                    },
                ),
                event_identity_keys=IDENTITY_PEER_KEYS,
            ),
        )
        # NB: no memory ingest here — that runs in the parallel ``memory_ingest`` node.
        return {"reply_text": reply_text, "reply_id": reply_id}

    @staticmethod
    def _read_answer(text: str, state: GraphState) -> Answer:
        """The turn's last answer, asked for in ``ReplyForm``; one that isn't the form is plain words. A form that had
        to be mended, and a feeling that was asked for and isn't there (the face stays at rest), are said once."""
        answer = read_answer(text)
        inbound_id = state.get("inbound_id", "")
        if answer.mended:
            log.warning("⚠️ Reply: its form was broken — its words were read out of it", inbound_id=inbound_id,
                        chars=len(answer.words))
        if answer.words and answer.expression is None and state.get("feelings"):
            log.warning(
                "⚠️ Reply: no feeling read from its answer — it goes with no expression",
                inbound_id=inbound_id,
                form_read=answer.in_form,  # False: plain words; True: the form, with no feeling of the list
            )
        return answer

    @graph_logged(captures={"usage", "decision"}, on_error="degrade")
    async def memory_ingest_node(self, state: GraphState, writer: StreamWriter) -> dict[str, Any]:
        """Persist the user/assistant turn to long-term memory (Graphiti windowed write).

        Split out of ``memory_out`` so it runs as a **parallel branch** alongside
        ``tts`` and rejoins only at the graph's end — the voice/text reply no longer
        waits on this (potentially multi-second) ingest. Reads the finalized reply
        that ``memory_out`` put in state. ``on_error="degrade"``: a memory-write
        failure must not fail a run whose reply already went out, nor interrupt the
        concurrent TTS branch (Graphiti's own errors are already caught inside
        ``_store_turn_memory``).
        """
        reply_text = state.get("reply_text") or ""
        reply_id = state.get("reply_id") or ""
        # An emoji alone answers the message too: the exchange is kept, with no reply to add to it
        if (not reply_text or not reply_id) and not state.get("emoji_alone"):
            observe(decision=("skipped", "no_reply"), output="stored: 0; no reply")
            return {}
        pending = after_turn.get()
        if pending is None:
            await self._store_turn_memory(state, writer, reply_text, reply_id)
            return {}
        # A turn the agent manager runs: the work goes on after the turn (after_turn.py), so the conversation's next
        # turn doesn't wait for it and this run's last save of the history comes before the next turn's. It keeps
        # this step's ledger place (the task copies the context), so Graphiti's rows still nest under it; its outcome
        # is its log line, as no stream reads its events once the run has ended.
        observe(decision=("stored", "after_turn"), output="stored after the turn")
        # The turn's clock has ended by then: the graph's calls take no share of it (backups.off_the_clock)
        pending.append(tasks.keep(
            off_the_clock(self._store_turn_memory(dict(state), _no_stream, reply_text, reply_id)),
            name=f"memory-after-turn-{state.get('inbound_id', '')}",
        ))
        return {}

    def _reply_knowledge_sources(self, state: GraphState) -> list[dict[str, Any]]:
        """Serialized knowledge sources to attach to the reply — only when chat citations are on."""
        if not self.prefs.cite_sources():
            return []
        return _serialize_knowledge_sources(state.get("knowledge_sources") or [])

    async def _set_extraction_job(self, state: GraphState) -> None:
        """The conversation's memory extraction job, set for this turn (``services/memory/extraction_jobs.py``). A
        failure here is logged and never stops the long-term write."""
        channel_id = int(state.get("chat_channel_id") or 0)
        if channel_id <= 0:
            return
        from ....services.memory import extraction_jobs

        try:
            await asyncio.to_thread(extraction_jobs.after_turn, self.services.workspace_path, channel_id,
                                    self.prefs.memory(), message_id=str(state.get("inbound_id") or ""))
        except Exception:  # the turn's long-term write goes on; the next turn sets the job again
            log.error("❌ memory extraction — its job couldn't be set · %s", state.get("inbound_id", "?"),
                      exc_info=True)

    async def _store_turn_memory(
        self,
        state: GraphState,
        writer: StreamWriter,
        reply_text: str,
        reply_id: str,
    ) -> None:
        # Memory extraction (Hiro Row 1 - Mind B) is a job of its own, set beside the long-term write: neither waits
        # for the other, and it needs no memory graph
        setting = tasks.keep(self._set_extraction_job(state),
                             name=f"memory-extraction-job-{state.get('inbound_id', '')}")
        try:
            await self._write_long_term(state, writer, reply_text, reply_id)
        finally:
            await setting

    async def _write_long_term(
        self,
        state: GraphState,
        writer: StreamWriter,
        reply_text: str,
        reply_id: str,
    ) -> None:
        memory_prefs = self.prefs.memory()
        if self.services.memory is None or not bool(getattr(memory_prefs, "enabled", False)):
            observe(decision=("skipped", "disabled"), output="stored: 0; disabled")
            return
        # Independent per-direction toggle: skip storage when memory extraction is off (read-only).
        if not bool(getattr(getattr(memory_prefs, "extraction", None), "enabled", True)):
            observe(
                decision=("skipped", "extraction_disabled"),
                output="stored: 0; extraction disabled",
            )
            return

        # Windowed batch ingestion (docs/memory-eval-vs-chat-parity.md → "Ingestion — implementation
        # design"): rather than write this one user turn, accumulate N exchanges per conversation and
        # ingest them as ONE two-speaker episode (agent turns as context, user-only extraction). The
        # controller reads the pending turns from the durable message store and splices the current
        # reply, so it needs a real channel to window over.
        channel_id = int(state.get("chat_channel_id") or 0)
        if channel_id <= 0:
            observe(decision=("skipped", "no_channel"), output="stored: 0; no channel")
            return

        # Lazy imports keep the windowing/data.db paths off this module's base import path.
        from hiro_commons.timestamps import utc_iso, utc_now

        from ....domain.character import get_character_name
        from ....services.memory import memory_saves
        from ....services.memory.windowed_ingest import ingest_pending_windows

        workspace_path = self.services.workspace_path
        ext = memory_prefs.extraction
        idle_hours = int(getattr(ext, "idle_flush_hours", 12))
        # A conversation whose save is failing is its job's (Ground B phase 10): the turn doesn't pay another try
        if await asyncio.to_thread(memory_saves.failing, workspace_path, channel_id):
            observe(decision=("skipped", "save_failing"), output="stored: 0; its save's job tries it again")
            return

        t0 = time.perf_counter()
        # Database reads: off the loop (Ground B)
        memory_user_id = await asyncio.to_thread(
            resolve_memory_user_id,
            data_user_id=state.get("data_user_id"),
            workspace_path=self.services.workspace_path,
        )
        memory_run_id = str(state.get("chat_channel_id") or state.get("thread_id") or "")
        character_id = state.get("character_id", "")
        character_name = await asyncio.to_thread(get_character_name, self.services.workspace_path, character_id)
        # Nest Graphiti's per-episode / per-operation ingest rows under THIS ``memory_ingest`` step:
        # ``substep_scope`` sets ``current_substep``, and the graph-ingest ledger borrows THIS node's
        # run id from ``current_entry`` (a chat turn has no ``current_run`` accumulator) so its rows
        # land as sub-rows of ``memory_ingest`` in the chat run — instead of spawning a standalone
        # ``graphiti_ingest`` run the Graph Runs page can't render. ``self._ledger_sink``
        # (passed inside the controller) turns those rows on. Token cost prices on those sub-rows, so
        # this node's own row carries no usage.
        speaker = await asyncio.to_thread(
            speaker_name,
            self.services.workspace_path,
            memory_user_id,
            (getattr(memory_prefs, "user_name", "") or "").strip(),
        )
        with substep_scope():
            try:
                result = await ingest_pending_windows(
                    self.services.memory,
                    workspace_path=self.services.workspace_path,
                    channel_id=channel_id,
                    user_id=memory_user_id,
                    run_id=memory_run_id,
                    character_id=character_id,
                    # Speaker labels: the turn's person (the owner: the user_name pref, the A1 anchor) + the
                    # character's display name.
                    user_name=speaker,
                    character_name=character_name,
                    window_turns=int(getattr(ext, "window_turns", 4)),
                    session_gap_minutes=int(getattr(ext, "session_gap_minutes", 120)),
                    chunk_min_tokens=int(getattr(ext, "chunk_min_tokens", 1000)),
                    # Splice the current reply so the current exchange completes with no lag — its
                    # external_id becomes ``reply_id`` when persisted downstream (reply.completed).
                    current_reply_id=reply_id,
                    current_reply_text=reply_text,
                    current_reply_at=utc_iso(utc_now()),
                    # The turn's own message: a conversation's first window starts at it, though later messages may be
                    # saved already (they arrive while this turn runs, and wait their turn)
                    current_message_id=str(state.get("inbound_id") or ""),
                    ledger_sink=self._ledger_sink,
                )
            except Exception as exc:
                from hiro_memory.conversation.results import MemoryClosed

                from ....services.ai_ask.gate import GateLimitReached

                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                observe(
                    fail={"code": "memory_store_failed", "message": str(exc), "decision": "failed"}
                )
                log.warning(
                    "❌ memory_out — store failed · %s",
                    state.get("inbound_id", "?"),
                    error=str(exc),
                    elapsed_ms=elapsed_ms,
                    exc_info=True,
                )
                # The conversation's save job takes it: a memory closing or a used limit is no failure of the window
                await asyncio.to_thread(memory_saves.after_turn, workspace_path, channel_id, idle_hours,
                                        failed=not isinstance(exc, (MemoryClosed, GateLimitReached)))
                return
        # Its trailing windows are saved by its job once the conversation has been quiet
        await asyncio.to_thread(memory_saves.after_turn, workspace_path, channel_id, idle_hours)

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        stored_count = result.facts
        # ``stored_count == 0`` is a NORMAL outcome — the window may still be accumulating (fewer
        # than N exchanges pending), or the flushed turns had no extractable facts. Not a failure
        # (Graphiti raises on real errors, caught above). Extraction token cost shows on the nested
        # Graphiti ingest sub-rows, not this parent row.
        # Trigger note (tuning): which flush trigger(s) fired this turn, e.g. "· 1 window: count".
        window_note = (
            f" · {result.windows} window(s): {', '.join(result.triggers)}" if result.triggers else ""
        )
        log.info(
            "✅ memory_out — windowed ingest · %s · %dms",
            state.get("inbound_id", "?"),
            elapsed_ms,
            stored=stored_count,
            windows=result.windows,
        )
        emit_outcome(
            writer,
            state,
            NodeOutcome(
                decision=("stored", "ok" if stored_count else "no_new_facts"),
                output=f"stored: {stored_count}{window_note}",
                event=(
                    GRAPH_MEMORY_STORED,
                    {
                        "count": stored_count,
                        "elapsed_ms": elapsed_ms,
                        # Flush-trigger telemetry for the Graph tab / tuning.
                        "windows": result.windows,
                        "triggers": list(result.triggers),
                    },
                ),
            ),
        )
