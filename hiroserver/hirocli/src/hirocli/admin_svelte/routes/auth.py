"""The admin's own sign-in (the plan's Phase 6), and one sign-in for the extensions' sites (Phase 8).

Every other ``/api`` route needs a signed-in session (``RequireSignIn`` below, added
as middleware in admin/run.py), then its rule (admin_svelte/route_rules.py). Sign-ins belong to the workspace this server runs
(the hosting workspace), whichever workspace the admin is looking at.

Permissions phase 2: a person opens the admin's pages their roles' core permissions reach
(domain/core_features.py), each route by its rule; someone whose roles reach none may call only the sign-in routes
and ``/api/apps`` (the dashboard's Apps card). An extension's site sends a signed-out browser here
(``/sign-in?for=<extension>&next=<path>``); once signed in, ``/api/auth/for/<extension>``
sends it back with a one-time code (runtime/sign_in_for_extensions.py). "Sign in with Home Assistant" is an option the
owner adds (People → Sign-in, domain/home_assistant_sign_in.py), run by the core itself: ``/api/auth/with/home_assistant``
sends the browser to Home Assistant's login page, ``/api/auth/with/callback`` asks Home Assistant who logged in. No app
takes part in a sign-in.

The session cookie is HttpOnly, SameSite=Lax (Phase 8, was Strict: an extension's site sends the
browser here, and a Strict cookie isn't sent on that arrival), and named after the admin port so two
workspaces' admins on one machine don't share it. A page opened at https has its own, Secure one
(``session_cookie``): each way signs in for itself, and every address given out follows the way the page
it is for was opened (hiro_channel_sdk.addresses).
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from urllib.parse import urlencode

from fastapi import APIRouter, Request, Response

from hirocli.admin_svelte.result_payload import api_failure
from fastapi.responses import JSONResponse, RedirectResponse
from hiro_channel_sdk.constants import CORE_TITLE
from hiro_channel_sdk.offers import SETUP_NEEDED
from hiro_channel_sdk.pictures import picture_path
from hiro_commons import switchboard
from hiro_commons.log import Logger
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from hiro_channel_sdk.addresses import over_https
from hirocli.domain.admin_sign_in import (
    SESSION_DAYS,
    check_password,
    end_session,
    session_person,
    start_session,
)
from hirocli.domain import callers
from hirocli.domain import home_assistant_sign_in as ha_sign_in
from hirocli.domain.access import admin_access
from hirocli.domain.app_pictures import core_picture
from hirocli.domain.https_certificates import HttpsCertificateError, HttpsCertificates
from hirocli.domain.people import anyone_signs_in, get_person, get_role, list_roles
from hirocli.domain.found_keys import FoundKey
from hirocli.domain.found_keys import hold as hold_found
from hirocli.domain.setup_link import spend as spend_link
from hirocli.domain.setup_link import state_of as link_state
from hirocli.services.setup.core_items import Context as SetupContext
from hirocli.services.setup.providers import check_found
from hirocli.tools.setup_items import SetupFillTool
from hirocli.runtime.app_pictures import picture_named
from hirocli.runtime.preferences_runtime import features_off
from hirocli.runtime.sign_in_for_extensions import (
    CODES,
    Site,
    app_entry,
    apps_to_open,
    back_url,
    extensions_page,
    find_site,
    list_sites,
    local_path,
    sites_for_roles,
)
from hirocli.services import home_assistant
from hirocli.services.home_assistant import HomeAssistantError

log = Logger.get("ADMIN.AUTH")

auth_router = APIRouter()

AUTH_PREFIX = "/api/auth/"
DEVICE_SETUP = "/api/set-up-device"  # Set up this device (routes/https.py): a new phone has nobody signed in on it
NEXT_APP = "/api/auth/sign-out/next"  # between two apps, when signing out of them all

HOME_ASSISTANT = "home_assistant"  # the one other way to sign in, the id its routes take

# Wrong passwords: at most this many per sign-in name, and per address, in the window, then wait. A fix (Ground B): it
# counted per name only, so guessing across many names was never slowed, and its list never shrank.
_MAX_FAILURES = 10
_MAX_FAILURES_PER_ADDRESS = 30  # one address tries several names (a family's shared laptop)
_FAILURE_WINDOW_S = 600.0
_MAX_TRACKED = 1000  # names and addresses kept at once: the oldest go first
_failures: dict[str, deque[float]] = defaultdict(deque)


class SignInBody(BaseModel):
    sign_in: str
    password: str


def _workspace_path(request: Request) -> Path:
    ctx = request.app.state.ctx
    return Path(ctx.workspace_path)


def session_cookie(admin_port: int, https: bool) -> str:
    """The sign-in's cookie, one name at http and another at https: a browser never lets an http page replace a secure
    cookie, so with one name signing in at http would fail silently once someone had signed in at https. ``__Host-``
    is the browser's own promise that only an https page of this very host set it."""
    name = f"hiro_admin_{admin_port}"
    return f"__Host-{name}" if https else name


def cookie_name(request: Request) -> str:
    """The cookie this request signs in with: the https one at https, the http one at http, never the other's."""
    return session_cookie(request.app.state.ctx.config.admin_port, over_https(request))


def client_address(request: Request) -> str:
    """Who is trying: the browser's address. The front door (Caddy, on this machine) passes it in X-Forwarded-For;
    from anywhere else that header is the caller's own words, so it is read only behind a loopback peer."""
    peer = request.client.host if request.client else ""
    if peer in ("127.0.0.1", "::1"):
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if forwarded:
            return forwarded
    return peer


def _recent(key: str, now: float) -> int:
    tries = _failures.get(key)
    if tries is None:
        return 0
    while tries and now - tries[0] > _FAILURE_WINDOW_S:
        tries.popleft()
    if not tries:
        del _failures[key]
        return 0
    return len(tries)


def _too_many_failures(name: str, address: str) -> bool:
    now = time.monotonic()
    return _recent(f"name:{name}", now) >= _MAX_FAILURES or _recent(f"addr:{address}", now) >= _MAX_FAILURES_PER_ADDRESS


def _count_failure(name: str, address: str) -> None:
    now = time.monotonic()
    for key in (f"name:{name}", f"addr:{address}"):
        _failures[key].append(now)
    if len(_failures) > _MAX_TRACKED:
        for key in [k for k in list(_failures) if _recent(k, now) == 0]:
            _failures.pop(key, None)
        while len(_failures) > _MAX_TRACKED:  # still too many in the window: the one whose last try is oldest goes
            del _failures[min(_failures, key=lambda k: _failures[k][-1])]


def _public(person: Any) -> dict[str, Any]:
    return {"person_id": person.person_id, "name": person.name, "sign_in": person.sign_in, "role_id": person.role_id,
            "role_ids": person.role_ids}


def _manager(request: Request) -> Any:
    return getattr(request.app.state.ctx, "extension_manager", None)


def _origin(request: Request) -> str:
    """This admin's address as the browser sees it (http://hiro.local behind Caddy; https there at https)."""
    return f"{'https' if over_https(request) else 'http'}://{_host(request)}"


def _host(request: Request) -> str:
    return request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc


def _set_session_cookie(request: Request, response: Any, token: str) -> None:
    response.set_cookie(
        cookie_name(request),
        token,
        max_age=SESSION_DAYS * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=over_https(request),
        path="/",
    )


def _drop_session_cookie(request: Request, response: Any) -> None:
    # secure said again: a browser ignores a __Host- cookie set without it, so it would stay
    response.delete_cookie(cookie_name(request), path="/", secure=over_https(request), httponly=True, samesite="lax")


def _to_sign_in_page(for_extension: str, next_path: str, error: str | None = None) -> RedirectResponse:
    """Back to the sign-in page, keeping where the browser was going (and why it didn't get there)."""
    query = {k: v for k, v in (("for", for_extension), ("next", next_path), ("signin_error", error)) if v}
    return RedirectResponse(f"/sign-in?{urlencode(query)}" if query else "/sign-in", status_code=303)


async def signed_in_person(request: Request) -> Any:
    """The person this request's session belongs to, or None."""
    # Asked even with no cookie: where a test environment's sign-in is off, everyone is one person (quick_person)
    token = request.cookies.get(cookie_name(request))
    return await run_in_threadpool(session_person, _workspace_path(request), token)


class RequireSignIn:
    """ASGI middleware: every /api route but /api/auth/* and Set up this device's needs a signed-in session. The person is kept on the
    request's state for the route's rule (route_rules.require_rule, a dependency of every /api route).

    Plain ASGI rather than Starlette's BaseHTTPMiddleware, which wraps streaming
    responses: the admin's live streams (SSE) pass through untouched.
    """

    def __init__(self, app: Any, ctx: Any) -> None:
        self.app = app
        self.workspace_path = Path(ctx.workspace_path)
        self.admin_port = ctx.config.admin_port

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        path = scope.get("path", "") if scope.get("type") == "http" else ""
        device_setup = path == DEVICE_SETUP or path.startswith(f"{DEVICE_SETUP}/")
        if path.startswith("/api/") and not path.startswith(AUTH_PREFIX) and not device_setup:
            request = Request(scope)
            token = request.cookies.get(session_cookie(self.admin_port, over_https(request)))
            person = await run_in_threadpool(session_person, self.workspace_path, token)
            if person is None:
                denied = api_failure("Sign in to the admin first.", 401)
                await denied(scope, receive, send)
                return
            scope.setdefault("state", {})["admin_person"] = person
            # Ground B phase 11: the route runs as its signed-in person, the caller every tool it calls reads
            caller = await run_in_threadpool(callers.of_person, self.workspace_path, person)
            with callers.acting(caller):
                await self.app(scope, receive, send)
            return
        if path.startswith(AUTH_PREFIX):
            # The sign-in's own routes: while the family list is empty (the first setup), the owner before setup
            setup = await run_in_threadpool(callers.before_setup, self.workspace_path)
            if setup is not None:
                with callers.acting(setup):
                    await self.app(scope, receive, send)
                return
        await self.app(scope, receive, send)


# ---------------------------------------------------------------------------
# Onboarding, phase 4: the setup link (domain/setup_link.py). Its code rides after # in the page's address, so the
# page sends it in a body, never in an address a log keeps.
# ---------------------------------------------------------------------------


class WelcomeCodeBody(BaseModel):
    code: str


class WelcomeOwnerBody(BaseModel):
    code: str
    name: str
    sign_in: str
    password: str


@auth_router.post("/auth/welcome/check")
async def welcome_check(body: WelcomeCodeBody, request: Request) -> Any:
    """What the link's code can do now: make the owner (good), or nothing (used: spent or replaced; owner: there is
    one). Opening the page spends nothing. A good link also answers the owner item, whose fields the page asks (nobody
    can sign in yet to read the setup list)."""
    workspace_path = _workspace_path(request)
    state = await run_in_threadpool(link_state, workspace_path, body.code.strip())
    item = await run_in_threadpool(_owner_item, workspace_path) if state == "good" else None
    return {"state": state, "item": item}


def _owner_item(workspace_path: Path) -> dict[str, Any]:
    from hirocli.services.setup.core_items import read_items

    return next(i for i in read_items(SetupContext(workspace_id="", path=workspace_path)) if i.id == "owner").model_dump()


@auth_router.post("/auth/welcome/owner")
async def welcome_owner(body: WelcomeOwnerBody, request: Request) -> Any:
    """The link's opener becomes the owner: the owner item's own save (its checks, its words), then the code is spent
    and they are signed in. A refusal keeps the code, so they can try again."""
    workspace_path = _workspace_path(request)
    state = await run_in_threadpool(link_state, workspace_path, body.code.strip())
    if state != "good":
        log.warning("⚠️ Setup link refused — " + ("the owner exists" if state == "owner" else "spent or replaced"))
        return api_failure("This link was used already, or a newer one replaced it. On the computer that runs Hiro, "
                           "get a new one: hiro setup link" if state == "used" else
                           "Hiro has its owner already: sign in instead.", 409)
    values = {"name": body.name, "sign_in": body.sign_in, "password": body.password}
    filled = await run_in_threadpool(SetupFillTool.fill_core, SetupContext(workspace_id="", path=workspace_path),
                                     "owner", values)
    if not filled.saved:
        return {"saved": False, "field": filled.field, "fix": filled.fix}
    await run_in_threadpool(spend_link, workspace_path)
    person = await run_in_threadpool(check_password, workspace_path, body.sign_in, body.password)
    if person is None:  # just made with these: a bug, and the page says to sign in
        log.error("❌ The owner made from the setup link can't sign in", sign_in=body.sign_in)
        return api_failure("You are the owner now, but signing in failed: sign in on the next page.", 500)
    token, _expires = await run_in_threadpool(start_session, workspace_path, person.person_id)
    log.info(f"✅ Owner made from the setup link — {person.name}", sign_in=person.sign_in)
    response = JSONResponse({"saved": True, "field": "", "fix": ""})
    _set_session_cookie(request, response, token)
    return response


class FoundKeyBody(BaseModel):
    provider_id: str
    env: str
    key: str


class WelcomeKeysBody(BaseModel):
    code: str
    keys: list[FoundKeyBody]


@auth_router.post("/auth/welcome/keys")
async def welcome_keys(body: WelcomeKeysBody, request: Request) -> Any:
    """The install hands over the AI keys it found in its terminal (with the person's yes), held for the wizard to pick.
    The setup link's code is the install's proof, as it is the opener's: only while nobody is the owner. Never logged,
    never answered back."""
    workspace_path = _workspace_path(request)
    if await run_in_threadpool(link_state, workspace_path, body.code.strip()) != "good":
        return api_failure("This setup link no longer works: the keys weren't kept.", 409)
    keys = [FoundKey(provider_id=k.provider_id, env=k.env, key=k.key.strip()) for k in body.keys]
    if (wrong := check_found(keys)) is not None:
        return api_failure(wrong, 400)
    await run_in_threadpool(hold_found, workspace_path, keys)
    log.info(f"🔑 AI keys found at install held for setup — {', '.join(k.provider_id for k in keys) or 'none'}")
    return {"held": [k.provider_id for k in keys]}


def _setup_left(workspace_path: Path) -> int:
    """The core's needed setup items not done yet (the welcome wizard shows until there are none)."""
    from hirocli.services.setup.core_items import read_items

    ctx = SetupContext(workspace_id="", path=workspace_path)
    return sum(1 for item in read_items(ctx) if item.level == SETUP_NEEDED and not item.done)


@auth_router.get("/auth/me")
async def who_am_i(request: Request) -> Any:
    person = await signed_in_person(request)
    workspace_path = _workspace_path(request)
    anyone = await run_in_threadpool(anyone_signs_in, workspace_path)
    role = await run_in_threadpool(get_role, workspace_path, person.role_id) if person else None
    off = await run_in_threadpool(features_off, workspace_path)
    access = await run_in_threadpool(admin_access, workspace_path, person.role_ids, off) if person else None
    names = {r.role_id: r.name for r in await run_in_threadpool(list_roles, workspace_path)} if person else {}
    # The other ways to sign in the sign-in page shows: Home Assistant, while the owner has it on and it is reached
    ha = await run_in_threadpool(ha_sign_in.read, workspace_path)
    offers = [{"id": HOME_ASSISTANT, "label": "Home Assistant"}] if ha.offered else []
    return {
            "signed_in": person is not None,
            "person": _public(person) if person else None,
            "role_name": role.name if role else None,
            # Every role they hold, in the roles' order (Permissions phase 5's UI kit reads them)
            "role_names": [names[r] for r in person.role_ids if r in names] if person else [],
            # Permissions phase 2: their keys in the core over all their roles, each core feature's level for the
            # pages (the menu and the tabs read them), and whether any page opens at all
            "owner": bool(access and access.owner),
            "core_keys": access.keys if access else [],
            "levels": access.levels if access else {},
            # The features the owner switched off as a whole: their pages and tabs are in nobody's menu
            "features_off": sorted(off),
            "can_open_settings": bool(access and (access.owner or access.opens_admin)),
            "anyone_signs_in": anyone,
            # Onboarding, phase 4: the core's needed setup items left (the owner's: the admin opens the welcome
            # wizard until there are none)
            "setup_left": await run_in_threadpool(_setup_left, workspace_path) if access and access.owner else 0,
            "sign_in_offers": offers,
            # A test environment and what its core reaches (its switchboard), for the banner on every page; None in
            # live and env0. The core's own: AI, voices, WhatsApp, and Home Assistant for its sign-in; the apps' other
            # systems are theirs.
            "place": switchboard.page(("ai", "voices", "whatsapp", "ha")),
        }


@auth_router.post("/auth/sign-in")
async def sign_in(body: SignInBody, request: Request) -> JSONResponse:
    name = body.sign_in.strip().lower()
    address = client_address(request)
    if _too_many_failures(name, address):
        log.warning("⚠️ Admin sign-in refused — too many wrong passwords", sign_in=name, address=address)
        return api_failure("Too many wrong passwords. Wait a few minutes and try again.", 429)
    workspace_path = _workspace_path(request)
    person = await run_in_threadpool(check_password, workspace_path, body.sign_in, body.password)
    if person is None:
        _count_failure(name, address)
        log.warning("⚠️ Admin sign-in failed — wrong name or password", sign_in=name, address=address)
        return api_failure("Wrong name or password.", 401)
    _failures.pop(f"name:{name}", None)
    token, _expires = await run_in_threadpool(start_session, workspace_path, person.person_id)
    log.info(f"✅ Admin signed in — {person.name}", sign_in=person.sign_in)
    response = JSONResponse({"person": _public(person)})
    _set_session_cookie(request, response, token)
    return response


async def _end_this_session(request: Request) -> None:
    person = await signed_in_person(request)
    await run_in_threadpool(end_session, _workspace_path(request), request.cookies.get(cookie_name(request)))
    if person is not None:
        log.info(f"Admin signed out — {person.name}", sign_in=person.sign_in)


def _next_app(host: str, sites: list[Site], https: bool, back_to: str) -> str:
    """Phase 8, signing out of both: the first of these apps' sign-out, which ends this browser's session there and
    comes back here for the rest (NEXT_APP), or the sign-in page once there are none. Pure.

    The core walks the apps itself: an app sends the browser on only to the core's own address, so a chain from app to
    app stopped at the first. An app whose kit can't follow to https is passed through at http, coming back here at
    http, which then goes on at https (``https`` says the browser started there)."""
    if not sites:
        origin = f"{'https' if https else 'http'}://{host}"
        return f"{origin}/sign-in" + (f"?{urlencode({'for': back_to})}" if back_to else "")
    first, rest = sites[0], sites[1:]
    here = "https" if https and first.follows_https else "http"
    query = {"left": ",".join(s.extension_id for s in rest), "for": back_to, "https": "1" if https else ""}
    back = f"{here}://{host}{NEXT_APP}?{urlencode({k: v for k, v in query.items() if v})}"
    return f"{first.at(https)}/api/auth/signout?{urlencode({'next': back})}"


def _https_is_on(workspace_path: Path) -> bool:
    try:
        return HttpsCertificates(workspace_path).state.on
    except HttpsCertificateError as exc:  # the names service says it on the Https setting; http always works
        log.warning("⚠️ Https's state can't be read: the sign-out ends at http", error=str(exc))
        return False


async def _online_sites(request: Request) -> list[Site]:
    return [s for s in await run_in_threadpool(list_sites, _manager(request), _workspace_path(request)) if s.online]


@auth_router.post("/auth/sign-out")
async def sign_out(request: Request) -> JSONResponse:
    await _end_this_session(request)
    # Phase 8: signing out of HiroLeague signs this browser out of the apps' sites too; the page goes there next.
    sites = await _online_sites(request)
    response = JSONResponse({"then": _next_app(_host(request), sites, over_https(request), "") if sites else None})
    _drop_session_cookie(request, response)
    return response


@auth_router.get("/auth/sign-out")
async def sign_out_from_an_app(request: Request) -> RedirectResponse:
    """Phase 8: an app's Sign out (?for=<app>, already signed out there) ends this browser's HiroLeague session and
    any other app's, then shows the sign-in page, which goes back to that app after the next sign-in."""
    for_extension = request.query_params.get("for", "")
    await _end_this_session(request)
    others = [s for s in await _online_sites(request) if for_extension not in (s.extension, s.extension_id)]
    response = RedirectResponse(_next_app(_host(request), others, over_https(request), for_extension), status_code=303)
    _drop_session_cookie(request, response)
    return response


@auth_router.get("/auth/sign-out/next")
async def sign_out_of_the_next_app(request: Request, left: str = "") -> RedirectResponse:
    """An app ended this browser's session and sent it back: on to the next one ``left`` names, by its id, else to the
    sign-in page. It names apps, never addresses, so it leads only to the sites the core knows."""
    asked = [i for i in left.split(",") if i]
    sites = {s.extension_id: s for s in await _online_sites(request)}
    https = over_https(request)
    if not https and request.query_params.get("https") == "1":  # back from an app that only knows http
        https = await run_in_threadpool(_https_is_on, _workspace_path(request))
    back_to = request.query_params.get("for", "")
    return RedirectResponse(_next_app(_host(request), [sites[i] for i in asked if i in sites], https, back_to),
                            status_code=303)


# ---------------------------------------------------------------------------
# Phase 8: one sign-in for the extensions' sites
# ---------------------------------------------------------------------------


@auth_router.get("/auth/for/{extension}")
async def sign_in_for(extension: str, request: Request, next: str = "/") -> RedirectResponse:
    """Send a signed-in browser back to an extension's site with a one-time code; else to the sign-in page."""
    person = await signed_in_person(request)
    if person is None:
        return _to_sign_in_page(extension, next)
    site = await run_in_threadpool(find_site, _manager(request), _workspace_path(request), extension)
    if site is None:
        log.warning("⚠️ Sign-in for an unknown site", extension=extension)
        return _to_sign_in_page("", "", f"No app called {extension} has a site to go back to.")
    # The same gate as the Apps card (Ground B): a code only for an app the person's roles open
    if not sites_for_roles([site], person.role_ids):
        log.warning(f"⚠️ Sign-in for an app their roles don't open — {person.name} · {site.title}", extension=extension)
        return _to_sign_in_page("", "", f"Your roles don't open {site.title}: ask the owner.")
    code = CODES.make_code(site.extension_id, person.person_id)
    log.info(f"⬆️ Signed-in browser sent back — {person.name} · {site.title}", url=site.url)
    return RedirectResponse(back_url(site, code, next, over_https(request)), status_code=303)


@auth_router.get("/auth/with/callback")
async def sign_in_with_callback(request: Request, code: str = "", state: str = "") -> RedirectResponse:
    """Home Assistant sent the browser back: the core asks Home Assistant who logged in, and starts a session for the
    family person that login is linked to."""
    started = CODES.finish(state)
    if started is None or not code:
        return _to_sign_in_page("", "", "The sign-in didn't come back as it started (another tab, or it took too long).")
    workspace_path = _workspace_path(request)
    ha = await run_in_threadpool(ha_sign_in.read, workspace_path)
    access_token = await run_in_threadpool(ha_sign_in.token, workspace_path)
    if not ha.offered or not access_token:
        return _to_sign_in_page(started.for_extension, started.next_path, "Signing in with Home Assistant is off.")
    try:
        person_token, refresh = await home_assistant.exchange_code(ha.address, f"{_origin(request)}/", code)
        ha_user_id, ha_name = await home_assistant.current_user(ha.address, person_token)
    except HomeAssistantError as exc:
        log.warning("⚠️ Home Assistant sign-in failed", error=str(exc))
        return _to_sign_in_page(started.for_extension, started.next_path, str(exc))
    if refresh:
        try:
            await home_assistant.revoke(ha.address, refresh)
        except HomeAssistantError as exc:  # signed in all the same; HA keeps an unused login in their profile
            log.warning("⚠️ Home Assistant's sign-in token wasn't handed back", error=str(exc))
    person_id = await run_in_threadpool(ha_sign_in.person_of, workspace_path, ha_user_id)
    person = await run_in_threadpool(get_person, workspace_path, person_id) if person_id else None
    if person is None:
        log.info(f"Home Assistant sign-in refused — {ha_name} isn't linked to anyone in the family list")
        return _to_sign_in_page(started.for_extension, started.next_path, (
            f"{ha_name}'s Home Assistant login isn't linked to anyone in the family list. The owner links it on "
            "People → Sign-in."))
    token, _expires = await run_in_threadpool(start_session, workspace_path, person.person_id)
    log.info(f"✅ Admin signed in — {person.name} · Home Assistant")
    if started.for_extension:
        target = f"/api/auth/for/{started.for_extension}?{urlencode({'next': started.next_path})}"
    else:
        target = started.next_path or "/"
    response = RedirectResponse(target, status_code=303)
    _set_session_cookie(request, response, token)
    return response


@auth_router.get("/auth/with/{method}")
async def sign_in_with(method: str, request: Request, next: str = "/") -> RedirectResponse:
    """Start signing in with Home Assistant: off to its own login page, with this admin's address as the client."""
    for_extension = request.query_params.get("for", "")
    workspace_path = _workspace_path(request)
    ha = await run_in_threadpool(ha_sign_in.read, workspace_path)
    if method != HOME_ASSISTANT or not ha.offered:
        return _to_sign_in_page(for_extension, next, "That way to sign in isn't available right now.")
    state = CODES.start(method, for_extension, local_path(next))
    origin = _origin(request)
    log.info("⬆️ Home Assistant sign-in started")
    return RedirectResponse(
        home_assistant.authorize_url(ha.browser_address, f"{origin}/", f"{origin}/api/auth/with/callback", state),
        status_code=303,
    )


@auth_router.get("/apps")
async def apps(request: Request) -> Any:
    """Phase 8: the extensions' sites this person's roles see (the dashboard's Apps card). The app switcher (UI kit)
    reads the same list, every app's own /api/apps alike: Hiro Core first, the app it is shown in marked ``here``
    (the Apps card leaves that one out), an app the owner switched off left out."""
    person = await signed_in_person(request)
    if person is None:
        return api_failure("Sign in first.", 401)
    sites = await run_in_threadpool(list_sites, _manager(request), _workspace_path(request))
    shown = apps_to_open(sites, person.role_ids)
    access = await run_in_threadpool(admin_access, _workspace_path(request), person.role_ids)
    core = {"extension": "hiroleague", "title": CORE_TITLE, "icon": "hiroleague", "url": _origin(request),
            "online": True, "here": True, "picture": picture_path("hiroleague", core_picture().hash),
            "extensions_url": extensions_page(_origin(request), access.levels)}
    return {"apps": [core, *({**app_entry(s, over_https(request)), "here": False,
                              "picture": picture_path(s.extension, s.picture)} for s in shown)]}


@auth_router.get("/apps/{extension}/picture")
async def app_picture(request: Request, extension: str, v: str = "") -> Any:
    """An app's own picture, for its tile (``picture`` above; every app answers the same for its own grid). ``v`` is
    its hash, so a browser keeps it."""
    picture = await run_in_threadpool(picture_named, _workspace_path(request), extension)
    if picture is None:
        return api_failure("That app has no picture.", 404)
    return Response(picture.data, media_type=picture.type, headers=picture.headers(v))
