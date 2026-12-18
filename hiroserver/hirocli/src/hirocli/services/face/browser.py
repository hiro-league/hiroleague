"""The browser that draws Hiro's face (Playwright's Chromium headless shell), downloaded by the core itself.

The core downloads it as its own account, with no admin rights, the way it downloads its local AI models: at its start,
where a channel that carries the face is on (WhatsApp), and only when this Playwright's build of it is missing.
Playwright keeps it in the account's own cache (``~/.cache/ms-playwright`` on Linux, ``%LOCALAPPDATA%\\ms-playwright``
on Windows), outside the releases, so a deploy keeps it; a release with a newer Playwright downloads its own build once,
and Playwright removes a build no install uses any more. On Linux the libraries the browser needs are the install's
(``hiro service install``, with admin rights: ``service_linux.py``).
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import time

from hiro_commons.log import Logger

log = Logger.get("FACE.BROWSER")

# Playwright's own installer, from the Python the core runs on: the build that matches the installed Playwright
INSTALL = ("-m", "playwright", "install", "--only-shell", "chromium")
# About 140 MB from Playwright's download site, on a slow line
FETCH_TIMEOUT_S = 900
# Linux: Playwright's own installer of the system packages its headless browser needs, which knows each system's names
# for them; apt leaves alone what is there
LIBRARIES = ("-m", "playwright", "install-deps", "chromium-headless-shell")
LIBRARIES_TIMEOUT_S = 900


class BrowserNotFetched(Exception):
    """The face's browser couldn't be downloaded. Expected: its words say why."""


def downloaded(output: str) -> bool:
    """Whether Playwright's installer downloaded something, from what it printed (nothing when the build was there).
    Pure."""
    return "downloaded to" in output


def last_words(output: str) -> str:
    """The installer's last non-empty line: what it said last, which names its failure. Pure."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[-1] if lines else ""


async def fetch() -> bool:
    """Downloads the face's browser when it is missing; True when it downloaded it, False when it was there. Raises
    :class:`BrowserNotFetched`."""
    started = time.monotonic()
    try:
        proc = await asyncio.create_subprocess_exec(sys.executable, *INSTALL, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT)
    except OSError as exc:
        raise BrowserNotFetched(f"Playwright's installer didn't start ({type(exc).__name__})") from exc
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=FETCH_TIMEOUT_S)
    except TimeoutError as exc:
        proc.kill()
        await proc.wait()
        raise BrowserNotFetched(f"the download took longer than {FETCH_TIMEOUT_S // 60} minutes") from exc
    except asyncio.CancelledError:  # the core stops: the installer stops with it, and starts again at the next start
        proc.kill()
        await proc.wait()
        raise
    output = out.decode("utf-8", errors="replace")
    if proc.returncode != 0:
        raise BrowserNotFetched(last_words(output) or f"Playwright's installer ended with code {proc.returncode}")
    fetched = downloaded(output)
    if fetched:
        log.info("⬇️ Face: downloaded the browser that draws Hiro's face",
                 elapsed_ms=round((time.monotonic() - started) * 1000))
    return fetched


def install_libraries() -> str:
    """Linux, inside ``hiro service install`` (root's): the system packages the face's browser needs, installed with
    apt where missing. Never fails the install: without them only the face doesn't go, and the core says so. Returns
    what to tell the person."""
    by_hand = ("Hiro's face on WhatsApp needs some system libraries that couldn't be installed: run "
               "`sudo hiro service install` again once the machine reaches its package sources")
    started = time.monotonic()
    try:
        result = subprocess.run(  # noqa: S603 — this Python's Playwright, fixed arguments, no shell
            [sys.executable, *LIBRARIES], capture_output=True, text=True, timeout=LIBRARIES_TIMEOUT_S, check=False,
            encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning("⚠️ Face: the libraries of the browser that draws Hiro's face weren't installed — HiroServer · "
                    "service", error=type(exc).__name__)
        return by_hand
    if result.returncode != 0:
        log.warning("⚠️ Face: the libraries of the browser that draws Hiro's face weren't installed — HiroServer · "
                    "service", error=last_words(result.stderr or result.stdout), code=result.returncode)
        return by_hand
    log.info("✅ Face: the libraries of the browser that draws Hiro's face are installed — HiroServer · service",
             elapsed_ms=round((time.monotonic() - started) * 1000))
    return "the system libraries for Hiro's face on WhatsApp are installed"


__all__ = ["BrowserNotFetched", "FETCH_TIMEOUT_S", "INSTALL", "LIBRARIES", "downloaded", "fetch", "install_libraries",
           "last_words"]
