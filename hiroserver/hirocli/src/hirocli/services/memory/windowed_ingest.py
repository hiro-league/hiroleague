"""Windowed batch ingestion controller (data.db + planner + memory facade).

The I/O layer that wraps the pure :mod:`windowing` planner: read the pending durable turns after a
conversation's memory watermark, splice the current (not-yet-durable) reply, plan the windows, and
ingest each as one two-speaker episode — advancing the watermark past exactly what was ingested.

Kept separate from the ``memory_out`` node so this orchestration is unit-testable with a fake
memory facade + a temp data.db (see ``test_windowed_ingest.py``). The node just gathers the values
from graph state/prefs and calls :func:`ingest_pending_windows`.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.one_at_a_time import OneAtATime

from hirocli.domain.memory_ingest_cursor import advance_cursor, get_cursor
from hirocli.domain.message_store import FAILED, list_messages
from hirocli.domain.said import in_history
from hirocli.services.ai_ask.gate import GateLimitReached

from hiro_memory.conversation.results import MemoryClosed
from hiro_memory.conversation.windowing import WinTurn, plan_windows
from hiro_memory.ledger import record_child

log = Logger.get("SVC.MEMORY.WINDOWED_INGEST")

# A conversation's windows are ingested one pass at a time: the memory step runs after its turn, so two of one
# conversation's passes (two turns, or a turn and its save's job) could read the same pending turns and ingest a window
# twice before either moved the watermark
_passes = OneAtATime()

# An inbound row whose turn never ran (the core's missed-messages notice reports it), and that notice itself: neither
# is a conversation Hiro had, so memory leaves both out (runtime/missed_messages.py)
_NOT_RUN = frozenset({"missed", "interrupted"})


class WindowFailed(Exception):
    """A window's save failed (its AI extraction, the graph): its place is unmoved, and its conversation's save job
    tries it again. The failure's own error is its cause, logged where it was caught."""


@dataclass(frozen=True)
class WindowIngestResult:
    """Outcome of a windowed-ingest pass, surfaced for observability/tuning: total facts learned
    and the flush trigger of each ingested window (``count`` / ``session_gap`` / ``size`` /
    ``idle``), in order. ``windows`` is the count. Empty on a no-op (start-from-now, nothing
    pending, or a still-accumulating sub-N batch)."""

    facts: int = 0
    triggers: tuple[str, ...] = field(default_factory=tuple)
    # Why the windows wait, in words, when the graph's AI limit is used (nothing stored, the place unmoved)
    held: str = ""

    @property
    def windows(self) -> int:
        return len(self.triggers)


def ordered_turns(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rows of a conversation that were a conversation Hiro had, oldest first, each reply right after its own
    message: what memory remembers and what each turn's history shows (``runtime/agent_graph/chat_history.py``).

    A message is saved when it arrives and waits its turn, so messages that arrive while Hiro answers are saved before
    that answer: by time alone, a reply would follow the wrong message. A reply names its message (``in_reply_to``)
    and is placed after it; one whose message is before this read (already ingested) is left out. Messages Hiro never
    ran (missed, or cut off by a stop) and what the house said (``domain/said.py``: the missed-messages notice, a reply
    that never ran, a part's state) are left out; what Hiro said on his own (a reminder, an app's message) stays."""
    kept = [r for r in rows if _was_a_turn(r)]
    replies: dict[str, list[dict[str, Any]]] = {}
    for r in kept:
        to = _in_reply_to(r)
        if to:
            replies.setdefault(to, []).append(r)
    ordered: list[dict[str, Any]] = []
    for r in kept:
        if _in_reply_to(r):
            continue  # placed after its own message below, or left out with it
        ordered.append(r)
        if _is_user(r):
            ordered.extend(replies.get(str(r.get("external_id") or ""), []))
    return ordered


def _rows_to_turns(rows: list[dict[str, Any]]) -> list[WinTurn]:
    """Map durable message rows (oldest-first) to planner turns (:func:`ordered_turns`). Any non-user sender (agent /
    assistant / system) is the ``agent`` side for windowing purposes."""
    return [
        WinTurn(
            external_id=str(r.get("external_id") or ""),
            role="user" if _is_user(r) else "agent",
            text=str(r.get("body") or ""),
            created_at=str(r.get("created_at") or ""),
        )
        for r in ordered_turns(rows)
    ]


def _splice_reply(turns: list[WinTurn], reply: WinTurn, message_id: str) -> None:
    """Put the turn's reply (not saved yet) right after its own message: messages that arrived while Hiro answered
    come after it. Without the message among the turns, at the end."""
    at = next((i for i, t in enumerate(turns) if t.external_id == message_id), None)
    if at is None:
        turns.append(reply)
        return
    at += 1
    while at < len(turns) and turns[at].role == "agent":  # after any reply of its own already saved
        at += 1
    turns.insert(at, reply)


def _metadata(row: dict[str, Any]) -> dict[str, Any]:
    meta = row.get("metadata")
    return meta if isinstance(meta, dict) else {}


def _is_user(row: dict[str, Any]) -> bool:
    return str(row.get("sender_type") or "") == "user"


def _in_reply_to(row: dict[str, Any]) -> str:
    return "" if _is_user(row) else str(_metadata(row).get("in_reply_to") or "")


def _was_a_turn(row: dict[str, Any]) -> bool:
    meta = _metadata(row)
    if not _is_user(row):
        return in_history(meta)
    agent = meta.get("agent") if isinstance(meta.get("agent"), dict) else {}
    error = agent.get("error") if isinstance(agent.get("error"), dict) else {}
    return not (_is_user(row) and agent.get("status") == FAILED and error.get("code") in _NOT_RUN)


async def ingest_pending_windows(
    memory: Any,
    *,
    workspace_path: Path,
    channel_id: int,
    user_id: int,
    run_id: str,
    character_id: str,
    user_name: str,
    character_name: str,
    window_turns: int,
    session_gap_minutes: int,
    chunk_min_tokens: int,
    current_reply_id: str,
    current_reply_text: str,
    current_reply_at: str,
    ledger_sink: Any | None = None,
    force_flush: bool = False,
    current_message_id: str = "",
    last_try: bool = False,
) -> WindowIngestResult:
    """Ingest whatever complete windows are now pending for ``channel_id``; return a
    :class:`WindowIngestResult` (facts + per-window flush triggers for observability/tuning).

    Watermark is the last USER message (a durable ``(created_at, external_id)`` compound cursor).
    On an absent cursor we "start from now" — pin the watermark to the latest durable message and
    ingest nothing historical (decision A). Otherwise we read the pending durable turns, splice the
    current reply (so the current exchange completes with no lag), plan windows, ingest each, and
    advance the watermark PER WINDOW — so a mid-loop failure leaves earlier windows committed and
    retries the rest, never re-ingesting. One pass at a time per conversation (``_passes``).

    ``current_message_id`` is the turn's own message: a conversation's first watermark is pinned just before it.

    A window that fails raises, its place unmoved, and the conversation's save job tries it again
    (``memory_saves.py``); on the job's ``last_try`` it is skipped instead, so the later windows are remembered."""
    async with _passes.hold(channel_id):
        return await _ingest_pending_windows(
            memory,
            workspace_path=workspace_path,
            channel_id=channel_id,
            user_id=user_id,
            run_id=run_id,
            character_id=character_id,
            user_name=user_name,
            character_name=character_name,
            window_turns=window_turns,
            session_gap_minutes=session_gap_minutes,
            chunk_min_tokens=chunk_min_tokens,
            current_reply_id=current_reply_id,
            current_reply_text=current_reply_text,
            current_reply_at=current_reply_at,
            ledger_sink=ledger_sink,
            force_flush=force_flush,
            current_message_id=current_message_id,
            last_try=last_try,
        )


async def _ingest_pending_windows(
    memory: Any,
    *,
    workspace_path: Path,
    channel_id: int,
    user_id: int,
    run_id: str,
    character_id: str,
    user_name: str,
    character_name: str,
    window_turns: int,
    session_gap_minutes: int,
    chunk_min_tokens: int,
    current_reply_id: str,
    current_reply_text: str,
    current_reply_at: str,
    ledger_sink: Any | None,
    force_flush: bool,
    current_message_id: str,
    last_try: bool,
) -> WindowIngestResult:
    cursor = await asyncio.to_thread(get_cursor, workspace_path, channel_id)

    # First-ever watermark for this conversation. Decision A is "don't back-fill an EXISTING
    # conversation's old history" — NOT "skip the current turn". So pin the watermark to the message
    # BEFORE the current turn's user message, then fall through and window the current turn normally.
    # A fresh / wiped conversation (only the current turn exists) gets an empty watermark, so turn 1 is
    # counted — not consumed as an un-ingested anchor (the earlier start-from-now bug).
    if cursor is None:
        rows = await list_messages(workspace_path, channel_id, limit=None)
        if not rows:
            return WindowIngestResult()
        # Just before the turn's own message: messages that came after it may be saved already (they wait their
        # turn), and its reply too (memory runs after the turn). Without it (the save's job), the last but one.
        ids = [str(r.get("external_id") or "") for r in rows]
        at = ids.index(current_message_id) if current_message_id in ids else len(rows) - 1
        prior = rows[at - 1] if at >= 1 else None
        wm_id = str(prior.get("external_id") or "") if prior else ""
        wm_at = str(prior.get("created_at") or "") if prior else ""
        await asyncio.to_thread(advance_cursor, workspace_path, channel_id, last_ingested_id=wm_id,
                                last_ingested_at=wm_at)
        cursor = {"last_ingested_id": wm_id, "last_ingested_at": wm_at}
        log.info(
            "🧭 memory windowing — first watermark · channel=%s · skip_prior_before=%s",
            channel_id,
            wm_id or "(none — fresh conversation)",
        )

    rows = await list_messages(
        workspace_path,
        channel_id,
        after=str(cursor.get("last_ingested_at") or ""),
        after_id=str(cursor.get("last_ingested_id") or ""),
        limit=None,
    )
    turns = _rows_to_turns(rows)
    # Splice the current reply (persisted downstream on reply.completed, so not durable here yet) to
    # complete the current exchange with no lag. Dedup in case persistence already raced it in.
    rid = (current_reply_id or "").strip()
    if rid and current_reply_text and not any(t.external_id == rid for t in turns):
        _splice_reply(turns, WinTurn(rid, "agent", current_reply_text, current_reply_at), current_message_id)

    # graphiti_core's token estimator drives the chunk guard (same one the corpus loader uses).
    from graphiti_core.utils.content_chunking import estimate_tokens

    windows = plan_windows(
        turns,
        window_turns=window_turns,
        session_gap_minutes=session_gap_minutes,
        chunk_min_tokens=chunk_min_tokens,
        user_name=user_name,
        character_name=character_name,
        estimate_tokens=estimate_tokens,
        # The save's job forces the trailing sub-N window out once the conversation is quiet.
        flush_all=force_flush,
    )
    if not windows:
        return WindowIngestResult()

    # The graph's AI profiles at their limits: the windows wait, their place unmoved, so a later turn or the save's
    # job stores them once a limit frees, without a failed ingest on every turn meanwhile. (A limit reached in the
    # middle refuses the graph's next call, GraphLimitReached: the window fails before its place moves.)
    from hirocli.services.knowledge.graph_factory import graph_limit_words

    held = await asyncio.to_thread(graph_limit_words, workspace_path)
    if held:
        log.info(
            "⏸️ memory windows wait — the graph's AI limit is used · ch=%s · windows=%d",
            channel_id,
            len(windows),
            reason=held,
        )
        return WindowIngestResult(held=held)

    total_facts = 0
    triggers: list[str] = []
    last_index = len(windows) - 1
    for index, window in enumerate(windows):
        try:
            result = await memory.add(
                window.body,
                user_id=user_id,
                run_id=run_id,
                character_id=character_id,
                metadata={
                    # Provenance anchor = the window's last user message id (episode uuid == point_id).
                    "message_id": window.episode_uuid,
                    # Last-turn time drives valid_at / cross-window supersession (see design § temporal).
                    "timestamp": window.reference_time,
                    # Body is a pre-rendered two-speaker transcript → don't re-prefix a speaker.
                    "prerendered": True,
                    "source": "conversation",
                    # Speaker names → bind {user}/{character} in the extraction clause so the extractor
                    # knows which labelled speaker is the human vs the assistant (roles are explicit).
                    "user_name": user_name,
                    "character_name": character_name,
                },
                ledger_sink=ledger_sink,
                # Rebuild the Kuzu FTS index once, after the last window (avoids a checkpoint per window
                # when a backlog flushes several at once).
                rebuild_fts=(index == last_index),
            )
        except (MemoryClosed, GateLimitReached):
            raise  # not the window's fault: it waits, unmoved and uncounted, for the next memory or a freed limit
        except Exception as exc:
            if not last_try:
                log.warning(
                    "⚠️ memory window failed — its save's job tries it again · ch=%s",
                    channel_id,
                    window=window.watermark_id, error_type=type(exc).__name__, error=str(exc),
                )
                # Its place unmoved: the job counts the failure and tries it again
                raise WindowFailed(f"memory window {window.watermark_id} failed") from exc
            await _skip(workspace_path, channel_id, window, exc)
            continue
        window_facts = int(getattr(result, "stored_count", 0) or 0)
        total_facts += window_facts
        triggers.append(window.trigger)
        # Per-window telemetry for tuning window_turns / session_gap_minutes: which trigger closed
        # this window, how many exchanges it held, and how many facts it produced.
        log.info(
            "✅ memory window — ch=%s · trigger=%s · exchanges=%d · facts=%d",
            channel_id,
            window.trigger,
            window.exchange_count,
            window_facts,
        )
        # Advance only AFTER a window is ingested → a crash never skips a window.
        await asyncio.to_thread(
            advance_cursor,
            workspace_path,
            channel_id,
            last_ingested_id=window.watermark_id,
            last_ingested_at=window.watermark_at,
        )
    return WindowIngestResult(facts=total_facts, triggers=tuple(triggers))


async def _skip(workspace_path: Path, channel_id: int, window: Any, exc: BaseException) -> None:
    """The window failed on its save's last try: its place moves past it, it is shown skipped in Graph Runs (under the
    save that tried it) and said in the log, so the conversation's later windows are remembered."""
    await asyncio.to_thread(
        advance_cursor,
        workspace_path,
        channel_id,
        last_ingested_id=window.watermark_id,
        last_ingested_at=window.watermark_at,
    )
    record_child(
        node="memory_window",
        status="error",
        output=f"skipped after its last try: {type(exc).__name__}",
        decision=("skipped", "failed_tries"),
        fail={"code": "window_skipped", "message": str(exc), "decision": "skipped"},
    )
    log.warning(
        "⚠️ memory window skipped after its last try — its facts aren't remembered · ch=%s",
        channel_id,
        window=window.watermark_id, exchanges=window.exchange_count, error_type=type(exc).__name__,
        error=str(exc),
    )


def speakers(workspace_path: Path, channel: Any, preferred_user_name: str) -> tuple[int, str, str]:
    """A conversation's memory user, its person's name and its character's name (blocking: database reads)."""
    from hirocli.domain.character import get_character_name
    from hirocli.domain.memory import resolve_memory_user_id, speaker_name

    return (
        resolve_memory_user_id(data_user_id=channel.user_id, workspace_path=workspace_path),
        speaker_name(workspace_path, channel.user_id, preferred_user_name),
        get_character_name(workspace_path, channel.character_id),
    )


__all__ = ["WindowFailed", "WindowIngestResult", "ingest_pending_windows", "speakers"]
