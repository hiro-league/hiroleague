"""A part's own log file: one file a day, `<name>-<YYYY-MM-DD>.jsonl` in its logs folder, kept KEEP_DAYS days in plain
files, then KEEP_MONTHS months in a compressed archive. (A child process's raw output uses the same rule with `.log`:
`<name>-<child>-<YYYY-MM-DD>.log`.)

The day is in the file's name, so nothing is ever renamed (on Windows a file a reader has open can't be), and a reader
knows which days a file holds without opening it. The day is the house's (local time); the lines inside say UTC.
At the first line of a new day the writer opens that day's file and moves the files older than KEEP_DAYS days into the
archive: `archive/<name>-<YYYY-MM>.jsonl.gz` in the logs folder, one file a month, each day added to it as one more
gzip member (a gzip reader reads them as one stream, in the order they were added). Archives older than KEEP_MONTHS
months are deleted. The archive folder is what the nightly backup keeps of a part's logs.

The whole folder also has a size limit the owner sets (limit): past it, the oldest whole files go first, across every
part. A file no daily rule covers (the traces, the old CSV files) goes after KEEP_DAYS days in the same pass.
"""

from __future__ import annotations

import gzip
import logging
import os
import re
import shutil
import stat
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import IO

KEEP_DAYS = 30
KEEP_MONTHS = 12
SUFFIX = ".jsonl"
CHILD_SUFFIX = ".log"
ARCHIVE = "archive"
_DAY = re.compile(r"^(?P<name>.+)-(?P<day>\d{4}-\d{2}-\d{2})(?P<suffix>\.[a-z]+)$")
_MONTH = re.compile(r"^(?P<name>.+)-(?P<month>\d{4}-\d{2})(?P<suffix>\.[a-z]+)\.gz$")
log = logging.getLogger("hiro.logging.daily")


def file_name(name: str, day: date, suffix: str = SUFFIX) -> str:
    return f"{name}-{day.isoformat()}{suffix}"


def day_of(path: Path, name: str, suffix: str = SUFFIX) -> date | None:
    """The day a file of `name` holds, or None when it isn't one of its daily files."""
    m = _DAY.match(path.name)
    if not m or m["name"] != name or m["suffix"] != suffix:
        return None
    try:
        return date.fromisoformat(m["day"])
    except ValueError:
        return None


def files(folder: Path, name: str, suffix: str = SUFFIX) -> list[tuple[date, Path]]:
    """`name`'s daily files in `folder`, newest first."""
    if not folder.is_dir():
        return []
    found = [(d, p) for p in folder.glob(f"{name}-*{suffix}") if (d := day_of(p, name, suffix)) is not None]
    return sorted(found, reverse=True)


def archive_name(name: str, month: date, suffix: str = SUFFIX) -> str:
    return f"{name}-{month.strftime('%Y-%m')}{suffix}.gz"


def archives(folder: Path, name: str, suffix: str = SUFFIX) -> list[tuple[date, Path]]:
    """`name`'s monthly archives (the first of their month, and the file), newest first."""
    where = folder / ARCHIVE
    if not where.is_dir():
        return []
    found = []
    for p in where.glob(f"{name}-*{suffix}.gz"):
        m = _MONTH.match(p.name)
        if m and m["name"] == name and m["suffix"] == suffix:
            try:
                found.append((date.fromisoformat(m["month"] + "-01"), p))
            except ValueError:
                continue
    return sorted(found, reverse=True)


def _months_back(day: date, months: int) -> date:
    """The first of the month `months` months before `day`'s month."""
    total = day.year * 12 + (day.month - 1) - months
    return date(total // 12, total % 12 + 1, 1)


def prune(folder: Path, name: str, today: date, keep_days: int = KEEP_DAYS, suffix: str = SUFFIX,
          keep_months: int = KEEP_MONTHS) -> list[Path]:
    """Move `name`'s files older than `keep_days` days (today counts as one) into their month's archive, then delete
    the archives older than `keep_months` months; the day files moved."""
    oldest = today - timedelta(days=keep_days - 1)
    moved = []
    for d, path in sorted(files(folder, name, suffix)):  # oldest first: a month's members stay in order
        if d >= oldest:
            continue
        target = folder / ARCHIVE / archive_name(name, d, suffix)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with path.open("rb") as src, gzip.open(target, "ab") as dst:
                shutil.copyfileobj(src, dst)
            path.unlink()
            moved.append(path)
        except OSError as exc:
            # In use (Windows) or gone already: the next day tries again. A member written twice (the copy done, the
            # delete refused) is the one cost, and only on a retry.
            log.warning("Logs: couldn't archive %s (%s); trying again tomorrow", path.name, exc)
    first_kept = _months_back(today, keep_months - 1)
    for month, path in archives(folder, name, suffix):
        if month < first_kept:
            try:
                path.unlink()
            except OSError as exc:
                log.warning("Logs: couldn't delete the old archive %s (%s)", path.name, exc)
    return moved


@dataclass(frozen=True)
class Limited:
    """What limit did: the files it deleted and their bytes; `over` when the folder is still past its limit after
    deleting all it may (today's files alone are past it); the house's day the oldest file kept was last written."""

    deleted: list[Path] = field(default_factory=list)
    freed: int = 0
    over: bool = False
    oldest_kept: str | None = None


@dataclass(frozen=True)
class _Found:
    path: Path
    size: int
    written: float  # its last write (mtime): a file's age, whatever its name says
    day: date  # the house's day of that write


def limit(folder: Path, max_bytes: int, today: date, spare: Collection[str] = (),
          keep_days: int = KEEP_DAYS) -> Limited:
    """Bring the logs folder within `max_bytes`, counting every file under it, subfolders included.

    - A file with no daily rule of its own (neither a daily file nor a monthly archive: the traces, the old CSV files,
      anything else) last written more than `keep_days` days ago goes, as a daily file would (today counts as one).
    - Then, while the folder is past the limit, whole files go, oldest last write first, whatever part wrote them.
    - Never a file last written today (the house's day), never one named in `spare` (a state file), never part of a
      file. A file that can't be deleted (in use, on Windows) is skipped with a warning; the next round tries again.
    - A subfolder this emptied goes too, except `archive/`.

    One process calls it (the server), so nothing else deletes here at the same time.
    """
    folder = Path(folder)
    if not folder.is_dir():
        return Limited()
    found = _scan(folder)
    total = sum(f.size for f in found)
    oldest_loose = today - timedelta(days=keep_days - 1)
    candidates = sorted((f for f in found if f.path.name not in spare and f.day < today), key=lambda f: f.written)
    kept = [f for f in found if f.path.name not in spare and f.day >= today]
    deleted: list[Path] = []
    freed = 0
    by_size: list[_Found] = []
    for f in candidates:
        if f.day < oldest_loose and not _has_own_rule(f.path, folder):
            gone = _delete(f, folder)
            if gone is None:
                kept.append(f)
                continue
            total -= f.size
            if gone:
                deleted.append(f.path)
                freed += f.size
        else:
            by_size.append(f)
    for f in by_size:
        if total <= max_bytes:
            kept.append(f)
            continue
        gone = _delete(f, folder)
        if gone is None:
            kept.append(f)
            continue
        total -= f.size
        if gone:
            deleted.append(f.path)
            freed += f.size
    _remove_emptied(folder, deleted)
    oldest = min(kept, key=lambda f: f.written, default=None)
    return Limited(deleted=deleted, freed=freed, over=total > max_bytes,
                   oldest_kept=oldest.day.isoformat() if oldest else None)


def _local_day(written: float) -> date:
    return datetime.fromtimestamp(written, UTC).astimezone().date()  # the house's day, as the files are named


def _is_link(entry: os.DirEntry[str]) -> bool:
    """A symlink, or on Windows a junction (any reparse point): it may lead outside the logs folder, so it is never
    followed, counted or deleted."""
    if entry.is_symlink():
        return True
    attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)  # Windows only
    return bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _scan(folder: Path) -> list[_Found]:
    """Every file under `folder`, subfolders included, with its size and last write."""
    found: list[_Found] = []
    waiting = [folder]
    while waiting:
        here = waiting.pop()
        try:
            entries = list(os.scandir(here))
        except OSError as exc:
            log.warning("Logs: couldn't read the folder %s (%s); its files aren't counted this round", here, exc)
            continue
        for entry in entries:
            try:
                if _is_link(entry):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    waiting.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    st = entry.stat(follow_symlinks=False)
                    found.append(_Found(Path(entry.path), st.st_size, st.st_mtime, _local_day(st.st_mtime)))
            except FileNotFoundError:
                continue  # gone between the listing and the look (a writer's temporary file, renamed): nothing to count
            except OSError as exc:
                log.warning("Logs: couldn't look at %s (%s); it isn't counted this round", entry.path, exc)
    return found


def _has_own_rule(path: Path, folder: Path) -> bool:
    """A daily file in the folder itself, or a monthly archive in `archive/`: prune keeps those by their own rule."""
    if path.parent == folder:
        m = _DAY.match(path.name)
        text = m["day"] if m else None
    elif path.parent == folder / ARCHIVE:
        m = _MONTH.match(path.name)
        text = m["month"] + "-01" if m else None
    else:
        return False
    if text is None:
        return False
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _delete(f: _Found, folder: Path) -> bool | None:
    """True when deleted; False when it was gone already (prune archived it meanwhile); None when it couldn't be."""
    try:
        f.path.unlink()
    except FileNotFoundError:
        return False
    except OSError as exc:
        # In use (Windows: a writer still holds yesterday's file until its first line of today) or refused: it stays,
        # and the next round tries again.
        log.warning("Logs: couldn't delete %s to keep the folder within its limit (%s); trying again next round",
                    f.path.relative_to(folder).as_posix(), exc)
        return None
    return True


def _remove_emptied(folder: Path, deleted: list[Path]) -> None:
    """Remove the subfolders the deletes left empty, deepest first; never the folder itself or `archive/`."""
    keep = {folder, folder / ARCHIVE}
    emptied: set[Path] = set()
    for path in deleted:
        parent = path.parent
        while parent not in keep and folder in parent.parents:
            emptied.add(parent)
            parent = parent.parent
    for where in sorted(emptied, key=lambda p: len(p.parts), reverse=True):
        try:
            if not any(where.iterdir()):
                where.rmdir()
        except OSError as exc:
            # A trace written into it meanwhile, or in use: an empty folder costs nothing, so it just stays
            log.debug("Logs: left the folder %s (%s)", where, exc)


class DailyFile(logging.Handler):
    """Writes each record's line into the day's file. Runs on the foundation's writer thread (never a caller's), so
    it may wait on the disk without holding anything up."""

    def __init__(self, folder: Path, name: str, keep_days: int = KEEP_DAYS) -> None:
        super().__init__()
        self.folder = Path(folder)
        self.name_ = name
        self.keep_days = keep_days
        self._day: date | None = None
        self._stream: IO[str] | None = None

    @property
    def path(self) -> Path | None:
        return self.folder / file_name(self.name_, self._day) if self._day else None

    def _today(self) -> date:
        return datetime.now().astimezone().date()  # the house's day (the lines say UTC)

    def _open(self, day: date) -> None:
        if self._stream is not None:
            self._stream.close()
        self.folder.mkdir(parents=True, exist_ok=True)
        self._day = day
        self._stream = (self.folder / file_name(self.name_, day)).open("a", encoding="utf-8", newline="\n")
        prune(self.folder, self.name_, day, self.keep_days)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            today = self._today()
            if today != self._day or self._stream is None:
                self._open(today)
            assert self._stream is not None
            self._stream.write(self.format(record) + "\n")
            self._stream.flush()  # a reader (the Logs page) reads the file as it grows
        except Exception:
            self.handleError(record)

    def close(self) -> None:
        self.acquire()
        try:
            if self._stream is not None:
                self._stream.close()
                self._stream = None
            self._day = None
        finally:
            self.release()
        super().close()
