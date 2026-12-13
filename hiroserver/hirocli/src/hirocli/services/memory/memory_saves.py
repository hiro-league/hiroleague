"""A conversation's memory save as a job (Ground B phase 10): the job table holds what the hourly idle sweep and the
cursor's failure count held before.

- **Each turn saves its own windows** (the memory step, ``runtime/agent_graph/nodes/memory.py``), then sets its
  conversation's job for when the conversation will have been quiet ``memory.extraction.idle_flush_hours``: the job
  then saves the trailing windows a turn leaves waiting (fewer exchanges than a window holds).
- **A window that fails** is the job's: the turn sets the job as failed once, due after the runner's first wait, and
  leaves the conversation's saves to it until a run succeeds. The job is allowed :data:`ALLOWED` failures: on its last
  try the window is skipped, so the conversation's later windows are remembered.
- **A closed memory, or the graph's AI limit used,** is no failure: the job asks for a later time.
- **A restart** takes the save up again: the job is in the table, and a run the stop cut off counts one failure.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from hiro_commons.log import Logger
from hiro_commons.timestamps import parse_iso8601_utc, utc_now

from ...domain import wake_ups
from ...domain.jobs_view import JobDetails
from ...domain.memory_ingest_cursor import (
    SAVE_PART,
    SAVE_WHAT,
    channel_of_save,
    last_message_at,
    save_purpose,
)
from ...domain.wake_ups import Job
from ...runtime.scheduler import JobFailed, JobRun, Later, retry_wait
from ..ai_ask.gate import GateLimitReached
from .windowed_ingest import WindowFailed, ingest_pending_windows, speakers

log = Logger.get("SVC.MEMORY.SAVES")

PART = SAVE_PART
# A window is tried this many times (each try pays its AI extraction), then skipped (Ground B: before, one bad window
# stopped its conversation's memory for good)
ALLOWED = 3
# A memory being rebuilt (a settings change) is back within moments
CLOSED_WAIT = timedelta(minutes=1)
# The graph's AI limit used, or memory switched off: looked at again within the hour, as the sweep did
LIMIT_WAIT = timedelta(hours=1)
OFF_WAIT = timedelta(hours=1)
FAILED_WORDS = "A part of the conversation couldn't be saved to memory"


def failing(workspace_path: Path, channel_id: int) -> bool:
    """Whether the conversation's save is failing: then its job tries it, and the turn doesn't (each try pays)."""
    job = wake_ups.get(workspace_path, PART, save_purpose(channel_id))
    return job is not None and job.failures > 0


def after_turn(workspace_path: Path, channel_id: int, idle_hours: int, *, failed: bool = False) -> None:
    """A turn saved its windows: the conversation's job waits until it has been quiet ``idle_hours``. ``failed``: the
    turn's save failed, so the job is set as failed once, due after the runner's first wait (blocking: call it off the
    loop)."""
    now = utc_now()
    at = now + retry_wait(1) if failed else now + _idle(idle_hours)
    wake_ups.set_job(workspace_path, PART, save_purpose(channel_id), at, what=SAVE_WHAT,
                     data={"channel": int(channel_id)}, failed_once=FAILED_WORDS if failed else "")


def _idle(idle_hours: Any) -> timedelta:
    return timedelta(hours=max(1, int(idle_hours or 12)))


class MemorySaves:
    """The memory part of the runner, over the agent manager's memory and the workspace's preferences."""

    def __init__(self, workspace_path: Path, memory: Callable[[], Any], preferences: Callable[[], Any]) -> None:
        self._workspace_path = workspace_path
        self._memory = memory
        self._preferences = preferences

    async def run(self, run: JobRun) -> Later | None:
        """The runner's call for one conversation's save."""
        path = self._workspace_path
        channel_id = channel_of_save(run.purpose)
        if channel_id is None:
            log.warning("⚠️ Memory: a save job for no conversation — dropped", purpose=run.purpose)
            return None
        now = utc_now()
        prefs = getattr(self._preferences(), "memory", None)
        ext = getattr(prefs, "extraction", None)
        if not getattr(prefs, "enabled", False) or not getattr(ext, "enabled", True):
            log.info("Memory: switched off — the conversation's save waits", channel=channel_id)
            return Later(now + OFF_WAIT)
        memory = self._memory()
        if memory is None:  # being built at start, or rebuilt after a settings change
            return Later(now + CLOSED_WAIT)

        from ...domain.conversation_channel import _get_channel_by_id

        channel = await asyncio.to_thread(_get_channel_by_id, path, channel_id)
        last = await asyncio.to_thread(last_message_at, path, channel_id)
        if channel is None or not last:  # deleted, or emptied: nothing to save
            return None
        quiet_at = parse_iso8601_utc(last) + _idle(getattr(ext, "idle_flush_hours", 12))
        quiet = quiet_at <= now
        user_id, person, character = await asyncio.to_thread(
            speakers, path, channel, (getattr(prefs, "user_name", "") or "").strip())
        from hiro_memory.conversation.results import MemoryClosed

        try:
            result = await ingest_pending_windows(
                memory,
                workspace_path=path,
                channel_id=channel_id,
                user_id=user_id,
                run_id=str(channel_id),
                character_id=channel.character_id,
                user_name=person,
                character_name=character,
                window_turns=int(getattr(ext, "window_turns", 4)),
                session_gap_minutes=int(getattr(ext, "session_gap_minutes", 120)),
                chunk_min_tokens=int(getattr(ext, "chunk_min_tokens", 1000)),
                current_reply_id="",
                current_reply_text="",
                current_reply_at="",
                # A quiet conversation's trailing windows go too; before that, only whole windows
                force_flush=quiet,
                last_try=run.job.failures + 1 >= ALLOWED,
            )
        except MemoryClosed:
            return Later(now + CLOSED_WAIT)
        except GateLimitReached:
            return Later(now + LIMIT_WAIT)
        except WindowFailed as exc:  # its warning is logged where the window failed
            raise JobFailed(FAILED_WORDS) from exc
        if result.held:
            return Later(now + LIMIT_WAIT)
        if result.windows:
            log.info(f"✅ Memory: {result.windows} window(s) of a conversation saved", channel=channel_id,
                     facts=result.facts, triggers=",".join(result.triggers))
        if not quiet:  # its trailing windows wait for the conversation to go quiet (new work: tries afresh)
            await asyncio.to_thread(self._wait_until, channel_id, quiet_at)
        return None

    def _wait_until(self, channel_id: int, at: datetime) -> None:
        wake_ups.set_job(self._workspace_path, PART, save_purpose(channel_id), at, what=SAVE_WHAT,
                         data={"channel": int(channel_id)})


def describe(workspace_path: Path) -> Callable[[Job], JobDetails]:
    """How the Background work page shows a save job: its conversation, a link to Chat channels."""

    def details(job: Job) -> JobDetails:
        from ...domain.conversation_channel import _get_channel_by_id

        channel_id = channel_of_save(job.purpose)
        channel = _get_channel_by_id(workspace_path, channel_id) if channel_id is not None else None
        name = channel.name if channel is not None else f"#{channel_id} (deleted)"
        return JobDetails([("Conversation", name)], "/chats", f'Save "{name}" to memory')

    return details


__all__ = ["ALLOWED", "PART", "MemorySaves", "after_turn", "describe", "failing"]
