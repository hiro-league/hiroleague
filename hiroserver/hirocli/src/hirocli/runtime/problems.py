"""What is wrong with Hiro now, for the admin (Michel, Dec 23, 2026).

- :func:`critical`: what stops Hiro for everyone, the bar above every admin page. Read from memory, so every open page
  can ask each half minute.
- :func:`attention`: what can wait, the dashboard's card: the core's other parts and connections, the apps that aren't
  connected, and what the house's health app sees. Nothing the bar already says.

The health app is whichever connected app offers :data:`HEALTH_METHOD` (NetHiro). It is asked for the person looking, so
it answers by their rights there.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal

from hiro_channel_sdk.approvals import NOT_ALLOWED
from hiro_channel_sdk.constants import ASKED_BY, FOR_PERSON
from hiro_channel_sdk.extension import ExtensionRequestError
from hiro_commons.log import Logger
from hiro_commons.timestamps import parse_iso8601_utc, utc_now
from pydantic import BaseModel, ValidationError

from .asks_between_extensions import offered_methods
from .channel_links import SHOWN_AFTER_S, TRYING
from .part_health import DOWN, STOPPED
from .part_notices import part_name

log = Logger.get("PROBLEMS")

# The channels people reach Hiro through: one of them down is critical
CRITICAL = ("whatsapp",)

HEALTH_METHOD = "net.summary"
HEALTH_PAGE = "/health"  # that app's page of it
HEALTH_WAIT_S = 6.0
_HEALTH_HOURS = 1  # the shortest board: only the state now is read
# Checks of what the core itself says here first
_CORE_SAYS = frozenset({"whatsapp"})
# The health apps that didn't answer last time: said in the log when it starts and when it ends, not at every ask
_silent: set[str] = set()
_HEALTH = {"down": ("is down", "error"), "attention": ("needs attention", "warn")}


class Problem(BaseModel):
    id: str
    title: str  # what is wrong, in a few words
    fix: str = ""  # why, and what helps
    since: str | None = None  # ISO 8601
    source: str = "Hiro Core"  # who noticed, by the name people read
    tone: Literal["error", "warn"]
    path: str  # the page it is dealt with on: the admin's, or the app's when ``app`` is set
    app: str = ""


class _HealthItem(BaseModel):
    id: int | str
    kind: str
    name: str
    state: str | None = None
    since: str | None = None
    reason: str | None = None


class _Board(BaseModel):
    items: list[_HealthItem]


class _Summary(BaseModel):
    board: _Board


def _part(ctx: Any, name: str) -> Problem | None:
    """A part of the core that is down: a channel's connection or program, the gateway, a server part."""
    link = ctx.channel_links.down(name)
    part = ctx.part_health.of(name)
    if part is not None and part.state in (DOWN, STOPPED):
        since, fix = part.since, f"{part.reason[:1].upper()}{part.reason[1:]}." if part.reason else ""
        if link is not None:
            since = link.down_since
    elif link is not None:
        since, fix = link.down_since, link.why or TRYING
    else:
        return None
    return Problem(id=f"part:{name}", title=f"{part_name(name)} is down", fix=fix, since=since, tone="error",
                   path=f"/extensions?settings={name}" if link is not None else "/extensions")


def critical(ctx: Any) -> list[Problem]:
    return [p for name in CRITICAL if (p := _part(ctx, name)) is not None]


def _parts(ctx: Any) -> list[Problem]:
    names = sorted({*ctx.part_health.snapshot(), *ctx.channel_links.all_down()} - set(CRITICAL))
    return [p for name in names if (p := _part(ctx, name)) is not None]


def _apps(rows: list[dict[str, Any]], connected: set[str]) -> list[Problem]:
    """The apps that are on and not connected. One seen a moment ago is starting again (a deploy)."""
    found = []
    before = utc_now() - timedelta(seconds=SHOWN_AFTER_S)
    for row in rows:
        seen = row.get("last_seen")
        if (row["kind"] != "app" or row.get("enabled") is False or row["extension_id"] in connected
                or not seen or parse_iso8601_utc(seen) > before):
            continue
        found.append(Problem(id=f"app:{row['name']}", title=f"{row['label']} is not connected", since=seen,
                             tone="warn", path="/extensions"))
    return found


async def _health(manager: Any, rows: list[dict[str, Any]], person_id: str) -> list[Problem]:
    """What the connected app that watches the house says is down or needs attention."""
    asked = next(((eid, live) for eid, live in manager.snapshot().items()
                  if HEALTH_METHOD in offered_methods(live["info"])), None)
    if asked is None:
        return []
    extension_id, live = asked
    name = str(live["name"])
    label = next((str(r["label"]) for r in rows if r["extension_id"] == extension_id), name)
    try:
        answer = await manager.request(extension_id, HEALTH_METHOD,
                                       {"hours": _HEALTH_HOURS, ASKED_BY: "hiroleague", FOR_PERSON: person_id},
                                       timeout=HEALTH_WAIT_S)
        items = _Summary.model_validate(answer).board.items
    except (ExtensionRequestError, ValidationError) as exc:
        if isinstance(exc, ExtensionRequestError) and exc.code == NOT_ALLOWED:
            return []  # this person may not see the house's health there
        if name not in _silent:
            _silent.add(name)
            log.warning(f"⚠️ Problems: {label} didn't say how the house is", app=name,
                        error=exc.message if isinstance(exc, ExtensionRequestError) else str(exc))
        return [Problem(id=f"{name}:silent", title=f"{label} did not say how the house is", source=label, tone="warn",
                        path=HEALTH_PAGE, app=name)]
    if name in _silent:
        _silent.discard(name)
        log.info(f"✅ Problems: {label} says how the house is again", app=name)
    found = []
    for item in items:
        if item.kind in _CORE_SAYS or item.state not in _HEALTH:
            continue
        words, tone = _HEALTH[item.state]
        found.append(Problem(id=f"{name}:{item.id}", title=f"{item.name} {words}", fix=item.reason or "",
                             since=item.since, source=label, tone=tone, path=HEALTH_PAGE, app=name))
    return found


async def attention(ctx: Any, rows: list[dict[str, Any]], person_id: str) -> list[Problem]:
    """``rows``: the list of extensions (``ExtensionListTool``). Down first, then the newest."""
    manager = ctx.extension_manager
    found = _parts(ctx)
    if manager is not None:
        found += _apps(rows, set(manager.snapshot()))
        found += await _health(manager, rows, person_id)
    newest = sorted(found, key=lambda p: p.since or "", reverse=True)
    return sorted(newest, key=lambda p: p.tone != "error")
