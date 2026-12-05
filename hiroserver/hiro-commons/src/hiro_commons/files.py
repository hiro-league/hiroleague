"""Files saved safely: a save writes a new file and swaps it in, so a file that exists is always whole.

- ``write_text(path, text)``: the text goes to a new file beside ``path`` (flushed to the disk), then replaces
  ``path`` in one step (``os.replace``). A crash or a power cut in the middle leaves the old file as it was. The file
  saved before is kept as ``<name>.bak`` (``kept_copy``), unless the caller asks for none (a file holding secrets).
- ``BrokenFileError``: a file that can't be read is an error with words for a person, naming the file and the copy
  kept before the last save. A loader raises it rather than starting from an empty file, which the next save would
  write over the real one. The kept copy is never read in its place: a stale copy must not win over a good file, so
  putting it back is a person's choice.

On Windows, ``os.replace`` fails while another program (an antivirus, an editor) holds the file open: the swap is
tried again a few times before the save fails.
"""

from __future__ import annotations

import contextlib
import os
import stat
import sys
import tempfile
import time
from pathlib import Path

BACKUP_SUFFIX = ".bak"
_REPLACE_TRIES = 10
_REPLACE_WAIT_S = 0.05  # grows with each try: about 2.75 s in all


class BrokenFileError(ValueError):
    """A saved file that can't be read: its words say which file, why, and where the copy before the last save is."""

    def __init__(self, path: Path, reason: str) -> None:
        kept = kept_copy(path)
        where = f" The copy from before the last save is {kept}." if kept.exists() else ""
        super().__init__(f"{path} can't be read ({reason}). It was left as it is.{where}")
        self.path = path
        self.reason = reason


def kept_copy(path: Path) -> Path:
    """Where the file saved before the last save is kept: ``<name>.bak`` beside it."""
    return path.with_name(path.name + BACKUP_SUFFIX)


def write_text(path: Path, text: str, *, keep_previous: bool = True, mode: int | None = None) -> None:
    """Save ``text`` to ``path`` safely (module notes). ``mode``: the new file's permissions on POSIX (default: the
    old file's, else the usual ones for a new file)."""
    write_bytes(path, text.encode("utf-8"), keep_previous=keep_previous, mode=mode)


def write_bytes(path: Path, data: bytes, *, keep_previous: bool = True, mode: int | None = None) -> None:
    """``write_text`` for bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    old_mode = _mode_of(path)
    if keep_previous and old_mode is not None:
        _swap_in(kept_copy(path), path.read_bytes(), old_mode)
    _swap_in(path, data, mode if mode is not None else old_mode)


def _swap_in(path: Path, data: bytes, mode: int | None) -> None:
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if sys.platform != "win32":
            # mkstemp makes the file 0600; keep the old file's permissions (or the usual ones for a new file).
            os.chmod(temp, mode if mode is not None else _default_mode())
        _replace(temp, path)
        _sync_folder(path.parent)
    except BaseException:
        with contextlib.suppress(OSError):  # the original error is what matters; a leftover temp file is harmless
            temp.unlink()
        raise


def _replace(temp: Path, path: Path) -> None:
    for attempt in range(1, _REPLACE_TRIES + 1):
        try:
            os.replace(temp, path)
            return
        except PermissionError:
            # Windows: another program holds the file open for a moment (an antivirus, an editor).
            if sys.platform != "win32" or attempt == _REPLACE_TRIES:
                raise
            time.sleep(_REPLACE_WAIT_S * attempt)


def _mode_of(path: Path) -> int | None:
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        return None


def _read_umask() -> int:
    umask = os.umask(0)
    os.umask(umask)
    return umask


# Read once, at import: os.umask can only be read by setting it, which would race with threads making files later.
_NEW_FILE_MODE = 0o666 & ~_read_umask()


def _default_mode() -> int:
    return _NEW_FILE_MODE


def _sync_folder(folder: Path) -> None:
    """The rename itself reaches the disk (POSIX; Windows has no folder handle for it)."""
    if sys.platform == "win32":
        return
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


__all__ = ["BACKUP_SUFFIX", "BrokenFileError", "kept_copy", "write_bytes", "write_text"]
