r"""The lab's events: a run, each machine's part and each step, as they happen, for CodeHiro's Lab page.

They ride on hiro-work's events (C:\hiro\logs\events.jsonl, the outbox ship.py sends to CodeHiro's Work area), each
with ``step`` one of the kinds below and ``run``, the run's id. CodeHiro folds them into the page (its
``service/lab.py``) and judges them there; the lab only says what happened. The logs stay on the PC: a failed step's
end carries its last lines, secrets taken out.

=================  =====================================================================================================
``lab-run``        start: ``areas``, ``by`` (``request`` or ``schedule``), ``schedule``, ``why`` (the reason given),
                   ``task`` (the task whose branch it tests; none on ``dev``), ``machines`` (each machine: ``machine``,
                   ``system``, ``host``, ``kind``, ``memory_mb``, ``cores``). progress: ``prepared`` (``commit``,
                   ``seconds``, ``words``). end: ``ok``, ``report`` (its file in the run's folder) or ``stopped`` (why
                   no machine started).
``lab-machine``    progress: ``machine``, ``state`` (``waiting`` with ``wait``, its turn or memory, and ``why``;
                   ``running`` with ``waited_s``), and the host's memory when read (``host_free_mb``,
                   ``host_keeps_mb``). end: ``machine``, ``outcome`` (``ran``, ``skipped``, ``machine fault``), ``why``,
                   ``kept``, ``steps`` and ``first_try`` (each step: ``stage``, ``group``, ``step``, ``outcome``,
                   ``seconds``, ``detail``, ``tail``), the truth the live steps are replaced by.
``lab-step``       start and end of one step: ``machine``, ``try`` (1, or 2 after a machine fault), ``stage``,
                   ``group``, ``name``; its end ``outcome``, ``seconds``, ``detail``.
``lab-release``    end: ``machine``, a kept machine made fresh and given back.
=================  =====================================================================================================

A step's ``stage`` is where it sits in the machine's flow: ``setup`` (the runner's own steps before the machine runs:
made, started, reached, the bundle in), ``probe`` (the machine's own steps inside it), an area (``install``...), or
``end`` (the runner's steps after: the run ended in time, the results out, a restart). ``outcome`` is one of
``passed``, ``product failure``, ``machine fault``, ``skipped``. Standard library only, as hiro-work.
"""

from __future__ import annotations

import contextlib
import json
import re
import sys
import threading
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "work"))
import ship  # beside hiro-work, which this folder isn't

RUN, MACHINE, STEP, RELEASE = "lab-run", "lab-machine", "lab-step", "lab-release"
SETUP, PROBE, END = "setup", "probe", "end"
MACHINE_AREA = "machine"
# A machine's own steps say where they sit in a live line: the probe inside it (``machine``), or a host's steps before
# and after the run inside (simone-vm.sh: ``setup``, ``end``). A failure in any is a machine fault
MACHINE_AREAS = {MACHINE_AREA: PROBE, SETUP: SETUP, END: END}
MARKER = "##lab|"  # a step's start or end said by the machine (steps.sh, steps.ps1), read from its output
TAIL_LINES = 40  # a failed step's last lines of log, sent with its end (CodeHiro can't read the PC's files)
TAIL_CHARS = 4000
# An event CodeHiro keeps is at most 32,000 characters (service/work.py, MAX_EVENT_CHARS): a machine's end with many
# failed steps drops their tails, the longest first, until it fits
MAX_CHARS = 30_000

# A secret in a log line: a value after a name that says it is one (token=..., "api_key": "...", Authorization:
# Bearer ...), or a provider's key by its form. The value becomes [hidden]; the name stays, so the line still reads
_NAMED = re.compile(
    r"""(?ix)
    (\b[\w.-]*(?:token|secret|password|passwd|api[_-]?key|access[_-]?key|private[_-]?key|authorization|cookie|work[_-]?key)
     [\w.-]*["']?\s*[:=]\s*(?:bearer\s+|basic\s+)?["']?)
    ([^\s"',;]+)
    """
)
_BEARER = re.compile(r"(?i)\b(bearer\s+)([A-Za-z0-9._~+/=-]{8,})")
_KEYS = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{30,}|gh[pousr]_[A-Za-z0-9]{30,}|xox[abpr]-[A-Za-z0-9-]{10,})\b")


def hide_secrets(text: str) -> str:
    """The text with every secret's value replaced by [hidden] (the logs.md rule: never a token or a key)."""
    text = _NAMED.sub(lambda m: m.group(1) + "[hidden]", text)
    text = _BEARER.sub(lambda m: m.group(1) + "[hidden]", text)
    return _KEYS.sub("[hidden]", text)


def tail(log: Path) -> str:
    """A step's last lines of log, secrets taken out; '' when it can't be read."""
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()[-TAIL_LINES:]
    except OSError:
        return ""
    return hide_secrets("\n".join(lines))[-TAIL_CHARS:]


def parse_marker(line: str) -> dict | None:
    """A step's start or end as the machine said it (``##lab|start|area|group|step`` or
    ``##lab|end|area|group|step|ok|seconds|detail``); None for any other line or a cut-off one."""
    if not line.startswith(MARKER):
        return None
    parts = line.rstrip("\r\n")[len(MARKER):].split("|", 6)
    if parts[0] == "start" and len(parts) == 4:
        _, area, group, name = parts
        return {"phase": "start", "area": area, "group": group, "name": name}
    if parts[0] == "end" and len(parts) == 7 and parts[4] in ("yes", "no", "skip") and parts[5].isdigit():
        _, area, group, name, ok, seconds, detail = parts
        return {"phase": "end", "area": area, "group": group, "name": name, "ok": ok, "seconds": int(seconds),
                "detail": detail}
    return None


def inside_stage(area: str) -> str:
    """The stage of a step a machine said: its own (the probe, or a host's step before or after), or its area's."""
    return MACHINE_AREAS.get(area, area)


def outcome_of(area: str, ok: str) -> str:
    """The same rule as fresh.py's: where a failed step sits decides."""
    if ok == "yes":
        return "passed"
    if ok == "skip":
        return "skipped"
    return "machine fault" if area in MACHINE_AREAS else "product failure"


def fit(event: dict) -> dict:
    """A machine's end made to fit one event: the longest tails dropped first, said in the step's tail."""
    while len(json.dumps(event)) > MAX_CHARS:
        steps = [s for s in [*event.get("steps", []), *(event.get("first_try") or [])] if len(s.get("tail", "")) > 60]
        if not steps:
            break
        longest = max(steps, key=lambda s: len(s["tail"]))
        longest["tail"] = "(its log's last lines were left out to fit; they are in the run's folder on the PC)"
    return event


class Events:
    """The events of one run, written to hiro-work's outbox from any of the run's threads."""

    def __init__(self, run: str, events: Path = ship.EVENTS) -> None:
        self.run = run
        self.events = events
        self._lock = threading.Lock()
        self._kicked = False

    def send(self, step: str, phase: str, **fields) -> None:
        """One event. Never fails the run: a log it can't write loses the page's view, not the test."""
        record = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "step": step, "phase": phase,
                  "run": self.run, **fields}
        with self._lock:
            try:
                ship.append(self.events, record)
            except OSError as e:  # the run goes on; the report is still written
                print(f"The lab's event for CodeHiro wasn't written ({type(e).__name__}: {e})", flush=True)
                return
            # The real log only: a test's never starts the sender
            if not self._kicked and self.events == ship.EVENTS:
                self._kicked = True
                with contextlib.suppress(OSError):
                    ship.kick(self.events)


current: Events | None = None  # the run's, set by fresh.py's main; None (a test, a module import): nothing is sent


def send(step: str, phase: str, **fields) -> None:
    if current is not None:
        current.send(step, phase, **fields)
