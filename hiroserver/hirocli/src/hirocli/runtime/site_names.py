"""Every name on the LAN, served by the core (docs/site-names-design.md): announced, and loaded into the front door.

An app's address setting claims its main name (``sites.claim {name, port}``); the owner adds extra names and other
sites (``hiro sites``); the core serves its own two (``<core name>.local``, the gateway's). At start, and on every change
(a claim, a removed app, ``hiro sites``), the core:

- announces each served name on the LAN (runtime/name_publisher.py: avahi on Linux, zeroconf on Windows and Mac), on
  the address set for it (``site_names_ip``, ``hiro extension names``), or else, on the core that runs the machine's
  front door, on the address the machine has now (runtime/lan_address.py), asked again each round;
- loads the front door's whole configuration through Caddy's admin API (runtime/front_door.py), when this core runs
  the machine's front door (``HIRO_FRONT_DOOR``, set by ``hiro service install``). A load Caddy refuses leaves it
  serving what it had; the core tries again until it takes one.

A machine with neither keeps the claims, and the claim's answer says so.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hiro_channel_sdk.constants import METHOD_SITES_CLAIM
from hiro_commons.log import Logger

from ..domain.config import core_ports
from ..domain.events import DomainEvent, DomainEventType, get_domain_event_bus
from ..domain.front_door import render
from ..domain.site_names import (
    Site,
    SiteNameError,
    check_house_name,
    check_name,
    claim,
    core_names_of,
    list_claims,
    list_other_sites,
    served,
    taken_by_core,
)
from . import lan_address
from .front_door import FrontDoor, FrontDoorError, from_environment
from .name_publisher import NamePublisher, make_publisher
from .request_handler import EXTENSIONS_ONLY, RequestContext, RequestRefused
from .whatsapp_for_extensions import sender_label

if TYPE_CHECKING:
    from .server_context import ServerContext

log = Logger.get("SITE_NAMES")


LAN_LOOKUP_S = 3.0  # how long a claim waits to hear whether another device answers to the name


class _quiet_os_error:
    """A failed look at the machine's own addresses: the name check goes on with the ones it has."""

    def __enter__(self) -> None:
        return None

    def __exit__(self, kind: object, exc: object, tb: object) -> bool:
        if isinstance(exc, OSError):
            log.warning("⚠️ Site names — this machine's addresses couldn't all be read", error=str(exc))
            return True
        return False


async def another_device(name: str, own: set[str]) -> str:
    """The address of another device on the network that answers to a one-word ``.local`` name; "" when none does,
    or nothing answers within LAN_LOOKUP_S (the system's resolver: mDNS on Linux with nss-mdns, Windows and the Mac)."""
    if name.count(".") != 1:
        return ""
    try:
        found = await asyncio.wait_for(asyncio.to_thread(socket.getaddrinfo, name, None, socket.AF_INET),
                                       timeout=LAN_LOOKUP_S)
    except (TimeoutError, OSError):  # nobody answers (the usual case for a free name)
        return ""
    others = sorted({str(entry[4][0]) for entry in found} - own)
    return others[0] if others else ""

RETRY_LOAD_S = 30.0  # a load Caddy refused (or Caddy away) is tried again this often


class SiteNames:
    """Announces every served name and keeps the front door in step. One per running server."""

    def __init__(self, ctx: ServerContext, *, front_door: FrontDoor | None = None, door_note: str = "") -> None:
        self._ctx = ctx
        if front_door is None and not door_note:
            front_door, door_note = from_environment()
        self._door = front_door
        self._door_note = door_note
        self._publisher: NamePublisher | None = None
        self._lock = asyncio.Lock()
        self._loaded = ""  # the configuration Caddy took last
        self._door_failed = ""  # why the last load failed (said once, and once more when it works again)
        self._clashes: frozenset[str] = frozenset()
        self._found = ""  # the machine's address as last found (only when none is set and this core runs the door)

    # -- the machine's setup -------------------------------------------------------------------

    @property
    def _cfg(self) -> Any:
        return self._ctx.config

    def _set_ip(self) -> str:
        return (self._cfg.site_names_ip or "").strip()

    def _own_addresses(self) -> set[str]:
        """This machine's IPv4 addresses: a name that answers with one of them is ours (an app's name announced here)."""
        import psutil

        own = {self._ip(), "127.0.0.1"}
        with _quiet_os_error():
            for addresses in psutil.net_if_addrs().values():
                own.update(a.address for a in addresses if a.family == socket.AF_INET)
        return {a for a in own if a}

    def _ip(self) -> str:
        """The address the names are announced on: the one set, else the machine's own (a new core, Nov 27, 2026:
        a fresh install announced nothing until someone ran `hiro extension names --ip`)."""
        return self._set_ip() or self._found

    async def _follow_address(self) -> bool:
        """Find the machine's address again; True when it changed. Only the core that runs the machine's front door
        finds it: a dev core (env1..env9, its address left empty on purpose) or a second workspace stays quiet, so
        two cores never announce the same name."""
        if self._set_ip() or self._door is None:
            return False
        found = await asyncio.to_thread(lan_address.find)
        if found == self._found:
            return False
        if found:
            log.info(f"Site names — announcing on {found}, this machine's address now", before=self._found or "none")
        else:
            log.warning("⚠️ Site names — this machine has no LAN address now: names aren't announced until it has one",
                        before=self._found)
        self._found = found
        return True

    def _core_names(self) -> list[Any]:
        return core_names_of(self._cfg)

    def taken(self) -> set[str]:
        """What no app or site may take: the core's own names. The tables refuse the rest."""
        return taken_by_core(self._cfg)

    def _publisher_for_ip(self) -> NamePublisher | None:
        ip = self._ip()
        if not ip:
            return None
        if self._publisher is None or getattr(self._publisher, "ip", ip) != ip:
            self._publisher = make_publisher(ip)
        return self._publisher

    # -- lifecycle -----------------------------------------------------------------------------

    async def run(self) -> None:
        """Serve every name, then follow each change and try a refused load again, until the server stops."""
        bus = get_domain_event_bus()
        bus.subscribe(DomainEventType.EXTENSION_REMOVED, self._on_change)
        bus.subscribe(DomainEventType.SITES_CHANGED, self._on_change)
        announcing: asyncio.Task[None] | None = None
        try:
            await self._follow_address()
            async with self._lock:
                sites, _ = await self._apply(announce=False)
            # A fix: the front door serves the names first, and they are announced on the LAN in the background,
            # kept here and stopped with the rest. Probing each name takes seconds, and a slow Windows 11 install
            # gave up waiting for the front door behind it (64 s against the install's 60 s).
            announcing = asyncio.create_task(self._retry(), name="site-names-announce")
            names = ", ".join(s.name for s in sites)
            if self._ip() or self._door:
                log.info(f"✅ Site names ready — {len(sites)} name(s)", names=names,
                         announcing=bool(self._ip()), front_door=self._door.admin.caddy if self._door else "")
            elif sites:
                log.info("Site names kept, not served — this machine isn't set up (hiro extension names, "
                         "hiro service install)", names=names)
            while True:
                await asyncio.sleep(RETRY_LOAD_S)
                if await self._follow_address() or self._door_failed:
                    await self._retry()
        finally:
            if announcing is not None:
                announcing.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await announcing
            bus.unsubscribe(DomainEventType.EXTENSION_REMOVED, self._on_change)
            bus.unsubscribe(DomainEventType.SITES_CHANGED, self._on_change)
            if self._publisher is not None:
                await self._publisher.close()

    async def _retry(self) -> None:
        """One round of serving the names (the front door, then the LAN): the first announcing at start, and each try
        again. A round that fails is logged, and the next one comes."""
        try:
            async with self._lock:
                await self._apply()
        except Exception:  # noqa: BLE001 — the loop must outlive one bad round (backend §1.3); logged with its traceback
            log.error("❌ Site names — a round of serving the names failed; the next one is in "
                      f"{RETRY_LOAD_S:.0f}s", exc_info=True)

    async def claim(self, extension_id: str, name: str, port: int) -> dict[str, Any]:
        """Give the extension its main name, announce it and proxy it; raises SiteNameError. A one-word ``.local``
        name is refused when it belongs to the house (Ground B): a known house name, this machine's own, or one
        another device on the network answers to."""
        clean = check_name(name, self._cfg.site_domain())
        check_house_name(clean, socket.gethostname())
        holder = await another_device(clean, self._own_addresses())
        if holder:
            log.warning(f"⚠️ Site name refused — {clean} · another device answers to it", address=holder,
                        extension_id=extension_id)
            raise SiteNameError("taken", f"{clean} already answers on the home network (another device): pick another name.")
        async with self._lock:
            kept, old = await asyncio.to_thread(claim, Path(self._ctx.workspace_path), extension_id, name, port,
                                                self.taken(), self._cfg.site_domain(),
                                                frozenset(core_ports(self._cfg)))
            _, (proxied, note) = await self._apply()
        if old:
            log.info(f"Site name dropped — {old} · replaced by {kept.name}", extension_id=extension_id)
        publisher = self._publisher if self._ip() else None
        published = publisher is not None and kept.name in publisher.announced
        if publisher is None:
            note = " ".join(n for n in ("This server isn't set up to announce names (hiro extension names); the "
                                        "name is kept for later.", note) if n)
        elif publisher.note:
            note = " ".join(n for n in (publisher.note, note) if n)
        return {"name": kept.name, "url": f"http://{kept.name}", "published": published, "proxied": proxied,
                "note": note}

    async def _on_change(self, event: DomainEvent) -> None:
        """A name changed elsewhere (an app removed, ``hiro sites``): serve what the tables hold now."""
        if not _same_place(event.workspace_path, self._ctx.workspace_path):
            return
        async with self._lock:
            await self._apply()
        if event.type == DomainEventType.EXTENSION_REMOVED and event.payload.get("site_name"):
            log.info(f"Site name gone with its app — {event.payload['site_name']} · {event.payload.get('name') or '?'}")

    # -- serving -------------------------------------------------------------------------------

    async def _apply(self, *, announce: bool = True) -> tuple[list[Site], tuple[bool, str]]:
        """Load exactly the served names into the front door, then announce them (unless ``announce`` is off); (the
        sites, (proxied, note)). The front door goes first: announcing a name waits seconds for the LAN."""
        workspace = Path(self._ctx.workspace_path)
        claims = await asyncio.to_thread(list_claims, workspace)
        others = await asyncio.to_thread(list_other_sites, workspace)
        plan = served(claims, self._core_names(), others)
        self._say_clashes(plan.clashes)
        loaded = await self._load(plan.sites)
        if announce:
            await self._announce({s.name for s in plan.sites if s.announce})
        return plan.sites, loaded

    async def _announce(self, names: set[str]) -> None:
        """Announce exactly ``names`` on the address they go on now; the old address's announcer stops."""
        old = self._publisher
        publisher = self._publisher_for_ip()
        if old is not None and old is not publisher:
            # The address changed or went: the names stop being announced on the old one
            await old.close()
            if publisher is None:
                self._publisher = None
        if publisher is not None:
            await publisher.sync(names)

    async def _load(self, sites: list[Site]) -> tuple[bool, str]:
        """Load the front door's whole configuration when it changed; (Caddy has it, a note when not)."""
        if self._door is None:
            return False, self._door_note
        text = render(sites, self._door.admin, http_port=self._door.http_port, bind=self._door.bind,
                      domain=self._cfg.site_domain())
        if text == self._loaded:
            return True, ""
        try:
            await self._door.load(text)
        except FrontDoorError as exc:
            reason = str(exc)
            if reason != self._door_failed:
                log.warning(f"⚠️ Front door — Caddy kept what it had; trying again every {RETRY_LOAD_S:.0f}s",
                            error=reason)
            self._door_failed = reason
            return False, reason
        if self._door_failed:
            log.info("✅ Front door — Caddy took the names again")
        self._door_failed = ""
        self._loaded = text
        proxied = sum(1 for s in sites if s.upstream)
        log.info(f"✅ Front door loaded — {proxied} name(s) proxied", names=", ".join(s.name for s in sites if s.upstream))
        return True, ""

    def _say_clashes(self, clashes: frozenset[str]) -> None:
        """Say once which of the core's names an app holds, and when the core takes one back."""
        for name in sorted(clashes - self._clashes):
            log.warning(f"⚠️ Site names — {name} is the core's, but an app claimed it first; the app keeps it")
        for name in sorted(self._clashes - clashes):
            log.info(f"✅ Site names — the core serves {name} now")
        self._clashes = clashes


def _same_place(a: object, b: object) -> bool:
    try:
        return Path(str(a)).resolve() == Path(str(b)).resolve()
    except OSError:
        return str(a) == str(b)


# ---------------------------------------------------------------------------
# sites.claim (extension → core)
# ---------------------------------------------------------------------------


async def handle_sites_claim(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    names: SiteNames | None = getattr(ctx.server_ctx, "site_names", None)
    if names is None:
        raise RequestRefused("invalid", "This HiroLeague can't set up app names.")
    extension_id = getattr(getattr(ctx.msg, "routing", None), "sender_id", "") or ""
    try:
        answer = await names.claim(extension_id, str(params.get("name") or ""), params.get("port"))
    except SiteNameError as exc:
        log.info(f"Site name refused — {sender_label(ctx)} · {exc.code}", name=params.get("name"))
        raise RequestRefused(exc.code, str(exc)) from exc
    log.info(f"✅ Site name claimed — {answer['name']} · {sender_label(ctx)}", port=params.get("port"),
             published=answer["published"], proxied=answer["proxied"])
    return answer


SITE_NAMES_REQUEST_HANDLERS: tuple[tuple[str, Any, frozenset[str]], ...] = (
    (METHOD_SITES_CLAIM, handle_sites_claim, EXTENSIONS_ONLY),
)
