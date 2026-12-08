"""What the core's logs keep, as the owner set it (``prefs.logs``; Hiro Row 1 - Ground B, phase 4).

- **The family's words:** the server's lines, and the lines other parts send its log store, keep a person's words only
  while the owner keeps them (hiro_commons.logging_foundation.words). Applied at start, and again at each save that
  changes ``logs``.
- **The folder's size:** once an hour, and at each save that changes ``logs``, the logs folder is brought within its
  limit: the oldest whole files go first, across every part's logs (daily.limit). Today's files are never deleted;
  when today's alone are past the limit, the log store keeps no more of the other parts' lines today, with one
  warning (log_store.pause_today), since a part that sends without end is what fills a disk.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_commons import tasks
from hiro_commons.log import Logger
from hiro_commons.logging_foundation import daily, words

from ..domain.preferences.models_logs import LogsPreferences
from ..services import log_store

if TYPE_CHECKING:
    from .server_context import ServerContext

log = Logger.get("LOGS")

EVERY_S = 3600
MB = 1024 * 1024


def apply_words(logs: LogsPreferences) -> None:
    words.keep(logs.keep_conversation_text)


def keep_within(folder: Path, logs: LogsPreferences) -> daily.Limited:
    """Bring the folder within the owner's limit (off the loop: it reads and deletes files)."""
    today = datetime.now().astimezone().date()
    limited = daily.limit(folder, logs.folder_limit_mb * MB, today, spare=log_store.STATE_FILES)
    if limited.deleted:
        log.info(f"🧹 Logs: {len(limited.deleted)} old files deleted — past 30 days, or the oldest past the folder's "
                 f"{logs.folder_limit_mb} MB", freed_mb=round(limited.freed / MB, 1),
                 oldest_kept=limited.oldest_kept or "")
    log_store.pause_today(limited.over)
    return limited


class LogKeeping:
    """The server's one keeper of its logs folder: the words switch and the size limit."""

    def __init__(self, ctx: ServerContext) -> None:
        self._ctx = ctx

    @property
    def _logs(self) -> LogsPreferences:
        return self._ctx.preferences.current.logs

    def start(self) -> None:
        apply_words(self._logs)
        self._ctx.preference_reactor.on_change("logs", self._changed, key="log-keeping")
        tasks.keep(self._every_hour(), name="log-keeping")

    async def _changed(self, _workspace: Path, _changes: dict[str, tuple[Any, Any]]) -> None:
        logs = self._logs
        apply_words(logs)
        log.info("⚙️ Logs: conversation text " + ("kept" if logs.keep_conversation_text else "left out"),
                 folder_limit_mb=logs.folder_limit_mb)
        await self._round()

    async def _round(self) -> None:
        try:
            await asyncio.to_thread(keep_within, Path(self._ctx.log_dir), self._logs)
        except Exception:  # the next round tries again; the folder only grows meanwhile
            log.error("❌ Logs: the folder couldn't be brought within its limit", exc_info=True)

    async def _every_hour(self) -> None:
        stop = self._ctx.stop_event
        while not stop.is_set():
            await self._round()
            try:
                await asyncio.wait_for(stop.wait(), timeout=EVERY_S)
            except TimeoutError:
                continue
