"""A service's secrets file (``NAME=value`` lines), read by the program itself where no service manager reads it.

On Linux systemd loads the file into the service's environment (``EnvironmentFile=``). Mac's launchd has no such
setting (a LaunchDaemon's plist is readable by everyone, so secrets can't go there). There and on Windows the service
passes the file's path instead and the program loads it at start. The format is the one systemd reads and
:func:`hiro_commons.systemd_service.render_env_file` writes: one ``NAME=value`` per line, ``#`` starts a comment, no
quotes, no spaces around ``=``.

The program writes a key typed in its pages back into the same file (:func:`write_env_values`), on all three systems.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path

from .log import Logger

log = Logger.get("SERVICE")

_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# What a value written here may hold: systemd reads a quote, a backslash and a space in its own way, so a value with one
# would come back as another; no provider's key has any
_VALUE_RE = re.compile(r"[\x21\x23-\x26\x28-\x5b\x5d-\x7e]+")


class EnvFileError(RuntimeError):
    """The secrets file can't be read; the message says which file and what to do."""


def parse_env_text(text: str) -> tuple[dict[str, str], list[int]]:
    """Return the variables a secrets file sets, and the numbers of the lines it couldn't read.

    A value is taken as written (systemd strips one pair of surrounding quotes; nobody writes them in this file, and
    a key with a quote in it must stay whole). A line that is neither a comment nor ``NAME=value`` is skipped and
    reported by number, never by its text: it may hold a key.
    """
    values: dict[str, str] = {}
    bad: list[int] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, value = line.partition("=")
        name = name.strip()
        if not sep or not _NAME_RE.match(name):
            bad.append(number)
            continue
        values[name] = value.strip()
    return values, bad


def load_env_file(path: Path, *, environ: dict[str, str] | None = None) -> list[str]:
    """Put the file's variables into the environment and return their names (never their values).

    A variable already in the environment is kept: the service sets only its own settings there, never a secret,
    and a file line must not change them. An empty value (``NAME=``) is left out, as an unset key.
    """
    target = os.environ if environ is None else environ
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError as exc:
        raise EnvFileError(
            f"The secrets file {path} is missing. Install the service again to make a new one "
            "(`hiro service install`), or point HIRO_SECRETS_FILE at the right file."
        ) from exc
    except OSError as exc:
        raise EnvFileError(f"The secrets file {path} can't be read ({exc.strerror or exc}).") from exc
    values, bad = parse_env_text(text)
    if bad:
        log.warning(
            "⚠️ Secrets file: some lines are not NAME=value and were skipped — HiroServer · service",
            path=str(path),
            lines=bad,
        )
    loaded = []
    for name, value in values.items():
        if value and name not in target:
            target[name] = value
            loaded.append(name)
    return loaded


def writable_value(value: str) -> bool:
    """Whether the file can hold this value and give it back the same: one word of plain characters, with no quote and
    no backslash."""
    return bool(_VALUE_RE.fullmatch(value))


def set_in_env_text(text: str, values: Mapping[str, str | None]) -> str:
    """The file's text with each variable set to its value, or no longer set (None); every other line as it was.

    A value takes the place of the variable's own line, else of the template's empty ``# NAME=``, else it goes at the
    end. A variable no longer set leaves ``# NAME=`` behind, as the template has it.
    """
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    for name, value in values.items():
        if not _NAME_RE.match(name) or (value is not None and not writable_value(value)):
            raise ValueError(f"{name} can't be written to a secrets file")  # never the value: it is a secret
        own = [i for i, line in enumerate(lines) if _sets(line, name)]
        empty = [i for i, line in enumerate(lines) if re.fullmatch(rf"\s*#\s*{name}\s*=\s*", line)]
        if value is None and not own:
            continue
        line = f"# {name}=" if value is None else f"{name}={value}"
        place = (own or empty)[:1]
        if place:
            lines[place[0]] = line
        else:
            lines.append(line)
        # The last line that sets a name wins, so a second one would win over the value just written
        lines = [text_line for i, text_line in enumerate(lines) if i not in own[1:]]
    return newline.join(lines) + newline


def _sets(line: str, name: str) -> bool:
    found, sep, _ = line.strip().partition("=")
    return bool(sep) and found.strip() == name


def write_env_values(path: Path, values: Mapping[str, str | None]) -> None:
    """Set or unset variables in the secrets file, keeping its other lines, its owner and its permissions. OSError when
    the file can't be read or written; it then holds what it held.

    Written in place: the file's folder is the administrator's (``/etc/hiro``), so the service can't swap a new file
    in. The new text goes over the old one and the file is cut to it afterwards, so it is never empty on the way.
    """
    with path.open("r+b") as fh:
        before = fh.read()
        after = set_in_env_text(before.decode("utf-8-sig"), values).encode("utf-8")
        if after == before:
            return
        try:
            _put(fh.fileno(), after)
        except OSError:
            _put(fh.fileno(), before)  # a full disk: the old text's room is still the file's
            raise


def _put(fd: int, content: bytes) -> None:
    os.lseek(fd, 0, os.SEEK_SET)
    left = memoryview(content)
    while left:
        left = left[os.write(fd, left):]
    os.ftruncate(fd, len(content))
    os.fsync(fd)
