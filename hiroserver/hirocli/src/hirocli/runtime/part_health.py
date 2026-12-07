"""The core's parts that can stop on their own, and how one that stopped is started again (Michel, Dec 3, 2026).

A part is a channel's program (WhatsApp, devices: extension_manager.py), the core's gateway (builtin_gateway.py) or a
part of the server itself (server_process.py). The core starts a channel's program or the gateway again itself, after a
wait that doubles at each restart in a row; it never exits so that the system restarts all of it. Past the restarts
allowed it counts as down, and keeps trying at the longest wait, for ever (Ground B, phase 6: it gave up, and stayed
down until Hiro restarted, while nobody was told). The waits and the number are advanced settings
(``prefs.channels``); a part that ran a while before it stopped starts a fresh count.

``PartHealth`` keeps what the status shows of each part: the admin reads it here, ``hiro status`` from the state file.
It tells the owner once when a part goes down and once when it is back (``on_turn``: the part notices, which hand one
event to the event hub; runtime/part_notices.py). A part is back once it has run :data:`BACK_AFTER_S` after a start,
so one that dies at each start is never said back.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from hiro_commons.log import Logger

from ..domain.config import PartState, mark_parts
from ..domain.preferences.models_channels import ChannelsPreferences

log = Logger.get("PARTS")

# A part that ran this long before it stopped counts as a fresh start: its next wait is the first one again.
STEADY_S = 600.0
# A part that was down is back once it has run this long after a start: one that dies at once is still down.
BACK_AFTER_S = 30.0

RUNNING = "running"
RESTARTING = "restarting"
DOWN = "down"
STOPPED = "stopped"

# The turns the owner is told about
WENT_DOWN = "down"
CAME_BACK = "back"

# Told on the loop when a part goes down or comes back: (part, turn, the wait between tries in s)
OnTurn = Callable[[str, str, float], None]


@dataclass(frozen=True)
class RestartWaits:
    """How one part is started again: its first wait, its longest, and the restarts in a row before it counts as down."""

    first_s: float
    longest_s: float
    allowed: int

    @classmethod
    def of(cls, prefs: ChannelsPreferences, *, slow: bool = False) -> RestartWaits:
        """The waits a part takes from the settings: the slow ones for a part that logs in to an outside service."""
        if slow:
            return cls(prefs.slow_restart_first_s, prefs.slow_restart_longest_s, prefs.restarts_before_giving_up)
        return cls(prefs.restart_first_s, prefs.restart_longest_s, prefs.restarts_before_giving_up)


class Restarts:
    """The restarts in a row of one part."""

    def __init__(self) -> None:
        self.in_a_row = 0

    def after_stop(self, ran_s: float, waits: RestartWaits) -> float:
        """The part stopped after running ``ran_s``: the wait before it is started again. Never gives up: past the
        restarts allowed it is the longest wait, for ever (:meth:`down` says so). A part that was down and then ran
        :data:`BACK_AFTER_S` was back: it starts a fresh count, so its next stop is a restart, not a second notice."""
        if ran_s >= STEADY_S or (self.in_a_row > waits.allowed and ran_s >= BACK_AFTER_S):
            self.in_a_row = 0
        self.in_a_row += 1
        if self.down(waits):
            return float(waits.longest_s)
        return float(min(waits.first_s * 2 ** (self.in_a_row - 1), waits.longest_s))

    def down(self, waits: RestartWaits) -> bool:
        """Past the restarts allowed: the part counts as down, and the owner is told."""
        return self.in_a_row > waits.allowed

    def reset(self) -> None:
        """Switched on again: a fresh count."""
        self.in_a_row = 0


def _now() -> datetime:
    return datetime.now(UTC)


def part_words(part: dict[str, object]) -> str:
    """A part's health as a person reads it (`hiro status`): "running", "restarting: it stopped on its own, restart 2
    of 5 at Thu 10:42 AM", "stopped: gave up after 5 restarts in a row"."""
    state = str(part.get("state") or "")
    reason = str(part.get("reason") or "")
    if state == RESTARTING:
        words = f"restarting: {reason}, restart {part.get('restarts')} of {part.get('restarts_allowed')}"
        next_at = part.get("next_at")
        if isinstance(next_at, str) and next_at:
            at = datetime.fromisoformat(next_at.replace("Z", "+00:00")).astimezone()
            words += f" at {at.strftime('%a')} {at.strftime('%I:%M %p').lstrip('0')}"
        return words
    if state == DOWN:
        words = f"down: {reason}" if reason else "down"
        next_at = part.get("next_at")
        if isinstance(next_at, str) and next_at:
            at = datetime.fromisoformat(next_at.replace("Z", "+00:00")).astimezone()
            words += f", next try {at.strftime('%a')} {at.strftime('%I:%M %p').lstrip('0')}"
        return words
    if state == STOPPED:
        return f"stopped: {reason}" if reason else "stopped"
    return state or "unknown"


def _iso(at: datetime) -> str:
    return at.isoformat().replace("+00:00", "Z")


class PartHealth:
    """Each part's health as the status shows it, kept on the server's context and in the state file."""

    def __init__(self, workspace_path: Path) -> None:
        self._workspace_path = workspace_path
        self._parts: dict[str, PartState] = {}
        # The parts the owner was told are down, until they are told each is back
        self._down: set[str] = set()
        self._on_turn: OnTurn | None = None

    def on_turn(self, handler: OnTurn) -> None:
        """Who tells the owner a part went down or came back (the part notices): set once, at start."""
        self._on_turn = handler

    def running(self, name: str) -> None:
        """Started. A part that was down stays down until it has run a while (:meth:`steady`)."""
        self._set(name, PartState(state=RUNNING, since=_iso(_now())))

    def steady(self, name: str) -> None:
        """The part has run :data:`BACK_AFTER_S` since its start: when it was down, it is back, and the owner is told."""
        if name in self._down:
            self._down.discard(name)
            log.info(f"✅ Parts: {name} is back after being down", part=name)
            self._tell(name, CAME_BACK, 0.0)

    def down(self, name: str, *, restarts: int, allowed: int, wait_s: float, reason: str,
             exit_code: int | None = None) -> None:
        """Past the restarts allowed: down, tried again every ``wait_s``. The owner is told once, on the way in."""
        now = _now()
        self._set(name, PartState(state=DOWN, since=_iso(now), reason=reason, restarts=restarts,
                                  restarts_allowed=allowed, next_at=_iso(now + timedelta(seconds=wait_s)),
                                  exit_code=exit_code))
        if name not in self._down:
            self._down.add(name)
            self._tell(name, WENT_DOWN, wait_s)

    def is_down(self, name: str) -> bool:
        return name in self._down

    def _tell(self, name: str, turn: str, wait_s: float) -> None:
        if self._on_turn is None:
            return
        try:
            self._on_turn(name, turn, wait_s)
        except Exception:  # telling the owner never stops the part's supervisor
            log.error("❌ Parts: the owner couldn't be told a part's state", part=name, turn=turn, exc_info=True)

    def restarting(self, name: str, *, restarts: int, allowed: int, wait_s: float, reason: str,
                   exit_code: int | None = None) -> None:
        now = _now()
        self._set(name, PartState(state=RESTARTING, since=_iso(now), reason=reason, restarts=restarts,
                                  restarts_allowed=allowed, next_at=_iso(now + timedelta(seconds=wait_s)),
                                  exit_code=exit_code))

    def stopped(self, name: str, *, reason: str, restarts: int = 0, exit_code: int | None = None) -> None:
        self._set(name, PartState(state=STOPPED, since=_iso(_now()), reason=reason, restarts=restarts,
                                  restarts_allowed=restarts, exit_code=exit_code))

    def gone(self, name: str) -> None:
        """No longer a part: switched off, or never started (a gateway run elsewhere)."""
        self._down.discard(name)
        if self._parts.pop(name, None) is not None:
            self._save()

    def of(self, name: str) -> PartState | None:
        return self._parts.get(name)

    def snapshot(self) -> dict[str, dict[str, object]]:
        return {name: part.model_dump() for name, part in self._parts.items()}

    def clear(self) -> None:
        """The server starts or ends: no part runs yet, or any more."""
        self._parts.clear()
        self._down.clear()
        self._save()

    def _set(self, name: str, part: PartState) -> None:
        self._parts[name] = part
        self._save()

    def _save(self) -> None:
        # A small file written on a part's change only (a start, a stop, a restart): on the loop, as the connection's
        # own state is (mark_connected), so two writes never race.
        try:
            mark_parts(self._workspace_path, self._parts)
        except OSError as exc:  # the status file is for the status only: the part goes on
            log.warning("⚠️ Couldn't write the parts' health to the state file", error=str(exc))
