"""One sign-in for HiroLeague and its extensions' own sites (the plan's Phase 8).

An extension's site (HomeHiro at http://homehiro.local) sends a signed-out browser to the core's
sign-in page. Once the browser is signed in here, the core sends it back to the site the extension
declared, with a one-time code; the extension redeems the code over its paired connection
(``auth.code``) and keeps its own sign-in. Contract: hiro_channel_sdk.constants (Phase 8 block) and
docs/phase8-one-sign-in-design.md.

No extension offers a way to sign in: "Sign in with Home Assistant" is the core's own (domain/home_assistant_sign_in.py),
so no app ever says who signed in.

What lives here: the one-time codes and the started Home Assistant sign-ins (memory only: they last minutes and die
with the process), the ``auth.code`` handler, and reading the sites extensions declare.
"""

from __future__ import annotations

import asyncio
import hashlib
import secrets
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode, urlsplit

from hiro_channel_sdk.addresses import at_https
from hiro_channel_sdk.constants import (
    AUTH_CODE_SECONDS,
    AUTH_ERROR_INVALID_CODE,
    CORE_EXTENSIONS_PATH,
    METHOD_AUTH_CODE,
    METHOD_AUTH_END,
    METHOD_SIGN_IN_HELD,
    METHOD_SITES_LIST,
    OFFER_KIND_SITE,
)
from hiro_commons import versions
from hiro_commons.log import Logger

from ..domain import app_pictures, approvals, person_tokens
from ..domain.extensions import list_paired_extensions, switched_off
from ..domain.access import admin_access
from ..domain.people import Person, get_person, get_role
from .request_handler import EXTENSIONS_ONLY, RequestContext, RequestRefused
from .whatsapp_for_extensions import sender_label

if TYPE_CHECKING:
    from .extension_manager import ExtensionManager

log = Logger.get("SIGN_IN")

# A sign-in started at Home Assistant's login page must come back within this long.
SIGN_IN_STATE_SECONDS = 600

# The release whose kit follows a person to https (its https cookie, its links): an app built with an older one is
# opened, signed in to and signed out of by http alone.
HTTPS_KIT = (0, 3, 38)

# The apps' order wherever they are listed (the app switcher in the admin and in every app, the Apps card), by their
# names in the core; the core itself comes before them. An app not named here comes after these, by its title.
APP_ORDER = ("code", "home", "net", "study", "train", "money", "eval", "design")


# ---------------------------------------------------------------------------
# What extensions declare
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Site:
    """An extension's own site (offers.shows, kind "site"): the Apps card's tile, and where to send people back."""

    extension_id: str
    extension: str  # the extension's name (HomeHiro: "home"), as ?for= names it
    title: str
    icon: str
    url: str  # its origin, e.g. http://homehiro.local
    roles: tuple[str, ...]  # () = every role
    online: bool
    follows_https: bool = False  # its kit can follow a person to https (HTTPS_KIT)
    picture: str = ""  # the hash of its own picture, as the core keeps it (domain/app_pictures.py); "" = none
    enabled: bool = True  # the owner's switch: off, it is in no list of apps to open (apps_to_open)

    def at(self, https: bool) -> str:
        """Its address for a page opened at https, or at http."""
        return at_https(self.url) if https and self.follows_https else self.url


def origin_of(url: str) -> str | None:
    """``scheme://host[:port]`` of an http(s) address, or None when it isn't one."""
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}"


def _offers(info: dict[str, Any], slot: str, kind: str) -> list[dict[str, Any]]:
    offers = info.get("offers") if isinstance(info, dict) else None
    items = offers.get(slot) if isinstance(offers, dict) else None
    return [i for i in items or [] if isinstance(i, dict) and i.get("kind") == kind]


def _site_from(extension_id: str, info: dict[str, Any], online: bool) -> Site | None:
    for item in _offers(info, "shows", OFFER_KIND_SITE):
        url = origin_of(str(item.get("url") or ""))
        if url is None:
            continue
        roles = tuple(str(r) for r in item.get("roles") or [] if r)
        return Site(
            extension_id=extension_id,
            extension=str(info.get("name") or ""),
            title=str(item.get("title") or info.get("name") or "App"),
            icon=str(item.get("icon") or ""),
            url=url,
            roles=roles,
            online=online,
            follows_https=versions.parse(str(info.get("built_with") or "")).numbers >= HTTPS_KIT,
        )
    return None


def _approved_site(workspace_path: Path, site: Site) -> Site | None:
    """Permissions phase 8: people, sign-in codes and card links go only to the address the owner approved. A new
    address waits, and the approved one stays in use meanwhile; an app approved for no address shows no card."""
    from hiro_channel_sdk.approvals import SITE_ADDRESS

    approval = approvals.read(workspace_path, site.extension_id)
    if approval is None or approval.approved is None:
        return site
    addresses = [origin_of(i.subject) for i in approval.approved if i.permission == SITE_ADDRESS]
    if site.url in addresses:
        return site
    kept = next((a for a in reversed(addresses) if a), None)
    return replace(site, url=kept) if kept else None


def list_sites(manager: ExtensionManager | None, workspace_path: Path) -> list[Site]:
    """Every paired extension's declared site: live info when connected, else what it last declared; at the address
    the owner approved (Permissions phase 8). In APP_ORDER, so a tile keeps its place when an app comes or goes."""
    live = manager.snapshot() if manager is not None else {}
    off = switched_off(workspace_path)
    pictures = app_pictures.hashes(workspace_path)
    sites: list[Site] = []
    seen: set[str] = set()
    for eid, conn in live.items():
        site = _site_from(eid, conn.get("info") or {}, online=True)
        if site is not None:
            seen.add(eid)
            if (site := _approved_site(workspace_path, site)) is not None:
                sites.append(site)
    for paired in list_paired_extensions(workspace_path):
        if paired.extension_id in seen:
            continue
        site = _site_from(paired.extension_id, paired.info or {}, online=False)
        if site is not None and (site := _approved_site(workspace_path, site)) is not None:
            sites.append(site)
    return sorted((replace(s, enabled=s.extension_id not in off, picture=pictures.get(s.extension_id, ""))
                   for s in sites), key=_place)


def _place(site: Site) -> tuple[int, str]:
    known = site.extension in APP_ORDER
    return (APP_ORDER.index(site.extension) if known else len(APP_ORDER), site.title.casefold())


def sites_for_roles(sites: list[Site], role_ids: list[str]) -> list[Site]:
    """The sites a person sees: a site that names roles shows to anyone holding any of them."""
    return [s for s in sites if not s.roles or any(r in s.roles for r in role_ids)]


def apps_to_open(sites: list[Site], role_ids: list[str]) -> list[Site]:
    """The apps a person is offered to open (the app switcher, the Apps card): those their roles see, without the
    ones the owner switched off. An app that is on but not connected stays, shown as away."""
    return [s for s in sites_for_roles(sites, role_ids) if s.enabled]


def find_site(manager: ExtensionManager | None, workspace_path: Path, extension: str) -> Site | None:
    """The site of the extension ?for= names (its name, or its id)."""
    for site in list_sites(manager, workspace_path):
        if extension in (site.extension, site.extension_id):
            return site
    return None


class AppNotOpen(ValueError):
    """An app a person can't be signed in to: nobody's site, or their roles don't open it. Its words are for people."""


def site_open_to(manager: ExtensionManager | None, workspace_path: Path, person: Person, extension: str) -> Site:
    """The one gate every sign-in code passes (a signed-in browser's, ``hiro extension sign-in``'s): the app's site,
    when the person's roles open it, as the Apps card shows it."""
    site = find_site(manager, workspace_path, extension)
    if site is None:
        log.warning("⚠️ Sign-in for an unknown site", extension=extension)
        raise AppNotOpen(f"No app called {extension} has a site to go back to.")
    if not sites_for_roles([site], person.role_ids):
        log.warning(f"⚠️ Sign-in for an app their roles don't open — {person.name} · {site.title}", extension=extension)
        raise AppNotOpen(f"Your roles don't open {site.title}: ask the owner.")
    return site


def back_url(site: Site, code: str, next_path: str, https: bool = False) -> str:
    """Where the browser goes back to: the extension's own route that redeems the code, at https when the browser is
    there."""
    return f"{site.at(https)}/api/auth/hiro?{urlencode({'code': code, 'next': local_path(next_path)})}"


def local_path(path: str | None) -> str:
    """Only a path on the same site, never another one ("//evil.example", "https://…")."""
    path = path or "/"
    return path if path.startswith("/") and not path.startswith(("//", "/\\")) else "/"


# ---------------------------------------------------------------------------
# One-time codes
# ---------------------------------------------------------------------------


@dataclass
class _Code:
    extension_id: str
    person_id: str
    expires: float


@dataclass
class _Started:
    """A sign-in started at Home Assistant's login page, waiting for the browser to come back."""

    method: str
    for_extension: str  # ?for= of the sign-in page ("" = the admin itself)
    next_path: str
    expires: float


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class SignInCodes:
    """One-time codes for extensions, and started Home Assistant sign-ins. Memory only: both last minutes."""

    def __init__(self) -> None:
        self._codes: dict[str, _Code] = {}
        self._started: dict[str, _Started] = {}

    def _prune(self, now: float) -> None:
        self._codes = {k: c for k, c in self._codes.items() if c.expires > now}
        self._started = {k: s for k, s in self._started.items() if s.expires > now}

    def make_code(self, extension_id: str, person_id: str) -> str:
        now = time.monotonic()
        self._prune(now)
        code = secrets.token_urlsafe(32)
        self._codes[_hash(code)] = _Code(extension_id, person_id, now + AUTH_CODE_SECONDS)
        return code

    def redeem(self, code: str, extension_id: str) -> str | None:
        """The person a code signs in, once, for the extension it was made for; else None."""
        now = time.monotonic()
        self._prune(now)
        found = self._codes.get(_hash(code or ""))
        if found is None or found.extension_id != extension_id:
            return None
        del self._codes[_hash(code)]
        return found.person_id

    def start(self, method: str, for_extension: str, next_path: str) -> str:
        now = time.monotonic()
        self._prune(now)
        state = secrets.token_urlsafe(24)
        self._started[state] = _Started(method, for_extension, next_path, now + SIGN_IN_STATE_SECONDS)
        return state

    def finish(self, state: str) -> _Started | None:
        """The started sign-in this state belongs to, once; else None (unknown, used or too old)."""
        self._prune(time.monotonic())
        return self._started.pop(state or "", None)


CODES = SignInCodes()


# ---------------------------------------------------------------------------
# auth.code (extension → core)
# ---------------------------------------------------------------------------


async def handle_auth_code(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    """An extension redeems the code the core sent its site: who signed in."""
    extension_id = getattr(getattr(ctx.msg, "routing", None), "sender_id", "") or ""
    person_id = CODES.redeem(str(params.get("code") or ""), extension_id)
    if person_id is None:
        log.warning(f"⚠️ Sign-in code refused — {sender_label(ctx)} · unknown, used or too old")
        raise RequestRefused(AUTH_ERROR_INVALID_CODE, "That sign-in has expired. Sign in again.")
    workspace_path = Path(ctx.server_ctx.workspace_path)
    person = await asyncio.to_thread(get_person, workspace_path, person_id)
    if person is None:
        raise RequestRefused(AUTH_ERROR_INVALID_CODE, "That person is no longer in the family list.")
    role = await asyncio.to_thread(get_role, workspace_path, person.role_id)
    # Permissions phase 8: the person's proof, for this app alone; its pages send it with what they ask for them
    token = await asyncio.to_thread(person_tokens.issue, workspace_path, person.person_id, extension_id)
    log.info(f"✅ Signed in through HiroLeague — {person.name} · {sender_label(ctx)}", role=person.role_id)
    return {
        "token": token,
        "person_id": person.person_id,
        "name": person.name,
        "role_id": person.role_id,  # the first of role_ids: what an app reads until it knows several (phase 5)
        "role_ids": person.role_ids,
        "role_name": role.name if role else person.role_id,
    }


# ---------------------------------------------------------------------------
# sites.list (extension → core): the app switcher
# ---------------------------------------------------------------------------


def extensions_page(origin: str, levels: dict[str, str]) -> str:
    """The admin's Extensions page at this address, for someone whose roles open it; else ""."""
    return f"{origin.rstrip('/')}{CORE_EXTENSIONS_PATH}" if levels.get("extensions", "no") != "no" else ""


def app_entry(site: Site, https: bool = False) -> dict[str, Any]:
    """One app as the Apps card and the app switcher show it, its address the way the page they are on was opened.
    ``picture`` is its hash: the admin and each app's kit make their own address of it."""
    return {"extension": site.extension, "title": site.title, "icon": site.icon, "url": site.at(https),
            "online": site.online, "picture": site.picture}


async def handle_sites_list(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    """The apps one person may open, for an app's app switcher: the sites their role sees, and whether their role
    opens HiroLeague's settings (the app then shows HiroLeague too). ``https``: the app's page was opened at https."""
    workspace_path = Path(ctx.server_ctx.workspace_path)
    person_id = str(params.get("person_id") or "")
    person = await asyncio.to_thread(get_person, workspace_path, person_id) if person_id else None
    if person is None:
        return {"apps": [], "opens_settings": False, "opens_extensions": False}
    sites = await asyncio.to_thread(list_sites, ctx.server_ctx.extension_manager, workspace_path)
    access = await asyncio.to_thread(admin_access, workspace_path, person.role_ids)
    return {
        "apps": [app_entry(s, params.get("https") is True) for s in apps_to_open(sites, person.role_ids)],
        # Permissions phase 2: any page of the admin their roles open (the field keeps its name: apps read it)
        "opens_settings": access.opens_admin,
        "opens_extensions": bool(extensions_page("", access.levels)),
        "core_picture": app_pictures.core_picture().hash,
    }


async def handle_auth_end(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    """Permissions phase 8: the person signed out of the app, so the proof the core gave it for them ends."""
    extension_id = getattr(getattr(ctx.msg, "routing", None), "sender_id", "") or ""
    token = str(params.get("token") or "")
    if token:
        await asyncio.to_thread(person_tokens.end, Path(ctx.server_ctx.workspace_path), token, extension_id)
    return {}


HELD_MAX = 5000  # proofs one ask may name: far beyond any app's sessions


async def handle_sign_in_held(params: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    """Ground B phase 11: which of the proofs an app keeps (by their hashes) the core still holds for that app, so the
    app drops the sessions of the others; asking counts as their use. Only the app's own: another app's hash is
    never held for it."""
    extension_id = getattr(getattr(ctx.msg, "routing", None), "sender_id", "") or ""
    raw = params.get("hashes")
    if not isinstance(raw, list) or len(raw) > HELD_MAX:
        raise RequestRefused("invalid_params", f"sign_in.held takes hashes: a list of at most {HELD_MAX}.")
    hashes = [str(h) for h in raw if isinstance(h, str) and h]
    held = await asyncio.to_thread(person_tokens.held, Path(ctx.server_ctx.workspace_path), hashes, extension_id)
    return {"held": held}


SIGN_IN_REQUEST_HANDLERS: tuple[tuple[str, Any, frozenset[str]], ...] = (
    (METHOD_AUTH_CODE, handle_auth_code, EXTENSIONS_ONLY),
    (METHOD_AUTH_END, handle_auth_end, EXTENSIONS_ONLY),
    (METHOD_SIGN_IN_HELD, handle_sign_in_held, EXTENSIONS_ONLY),
    (METHOD_SITES_LIST, handle_sites_list, EXTENSIONS_ONLY),  # the app switcher in every app
)
