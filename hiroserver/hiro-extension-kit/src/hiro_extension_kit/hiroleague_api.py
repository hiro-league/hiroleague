"""Settings → HiroLeague: the core's address, the app's own address (Phase 8; a name the core sets up since the site
names change), pairing, the test call (hiroleague.py keeps the connection), and what waits for the owner's approval in
HiroLeague (Permissions phase 8)."""

from typing import Any, Literal

from fastapi import APIRouter, Request, Response
from hiro_channel_sdk.addresses import same_way
from pydantic import BaseModel

from .auth.api import caller
from .hiroleague import link

router = APIRouter()


class CoreInfo(BaseModel):
    name: str
    version: str
    workspace: str = ""
    admin_port: int | None = None  # Phase 7b: the core's admin web port


class WaitingItem(BaseModel):
    """Something the app asks to do that waits for the owner's yes in HiroLeague (its Extensions page)."""

    permission: str  # the SDK's id ("ai.search")
    subject: str = ""  # what it names, where it has one: the app asked, the address, "<name>:<port>"
    words: str  # what it is, for people: "use the search models: turn texts into vectors and rank them"


class HiroLeagueStatus(BaseModel):
    url: str  # the core's extension address, e.g. ws://127.0.0.1:18082; "" when not set
    status: str  # no_address | not_paired | connecting | connected | disconnected | stopped
    error: str | None = None  # why it isn't connected, in words
    core: CoreInfo | None = None  # while connected
    admin_url_set: str = ""  # the admin's address as set here; "" = derived
    admin_url: str = ""  # where the app's links open the core's admin ("" while unknown)
    site_url_set: str = ""  # Phase 8: the app's address as set here; "" = the default
    site_url: str = ""  # Phase 8: the app's address declared to the core (its Apps card, where sign-in comes back)
    site_label: str | None = None  # site_url's name for the form: home (home.hiro.local), nethiro (nethiro.local)
    site_kind: Literal["subdomain", "local"] | None = None  # None: site_url isn't one of the two names
    domain: str = "hiro.local"  # the core's own name, a subdomain's suffix (its welcome's domain; hiro.local by default)
    # Permissions phase 8: what waits for the owner's approval in HiroLeague, as the core last said ([]: nothing)
    waiting: list[WaitingItem] = []


class HiroLeagueTest(BaseModel):
    core: CoreInfo
    elapsed_ms: int


class UrlIn(BaseModel):
    url: str  # "" clears it


class AdminUrlIn(BaseModel):
    url: str  # "" = derive it from the core's host and admin port


class SiteNameIn(BaseModel):
    """The app's name: a subdomain label (home → home.hiro.local) or a one-word .local name (abc → abc.local)."""

    label: str
    kind: Literal["subdomain", "local"]


class SiteNameOut(BaseModel):
    """The core's answer to the claim (sites.claim) and Settings → HiroLeague as it now is."""

    name: str  # e.g. home.hiro.local
    url: str  # http://<name>, now the app's address
    published: bool  # the name is on the LAN (mDNS)
    proxied: bool  # the core's web proxy sends the name to the app
    note: str = ""  # why not published or proxied, in the core's words
    status: HiroLeagueStatus


class PairIn(BaseModel):
    code: str


class AppTile(BaseModel):
    """One app in the app switcher: the core's Apps card entry, `here` = the app it is shown in."""

    extension: str  # its name in the core ("net"); "hiroleague" for the core itself
    title: str
    icon: str  # a name the UI kit draws ("network"), "hiroleague" = the core's logo
    url: str
    online: bool  # connected to HiroLeague now
    here: bool
    picture: str = ""  # its own picture, under this app's /api/ ("apps/net/picture?v=…"); "" = none: `icon` is drawn
    extensions_url: str = ""  # the core's own tile: its Extensions page, for someone who may open it


class AppsOut(BaseModel):
    apps: list[AppTile]


@router.get("/api/apps")
async def apps(request: Request) -> AppsOut:
    """The app switcher (the grid in the menu's head, UI kit): the apps the person using this app may open. The core
    answers the same at its own /api/apps. Anyone with a role may ask (the kit's own rule, auth/guard.py)."""
    c = await caller(request)
    return AppsOut.model_validate({"apps": await link.apps_for(c.user_id, request)})


@router.get("/api/apps/{extension}/picture", response_class=Response)
async def app_picture(extension: str, v: str = "") -> Response:
    """An app's own picture, as the grid shows it (`AppTile.picture`). `v`: its hash, so a browser keeps it."""
    picture = await link.picture_of(extension, v)
    return Response(picture.data, media_type=picture.type, headers=picture.headers(v))


def _status(status: dict[str, Any], request: Request) -> HiroLeagueStatus:
    """The link's status for this page: its links to the core's admin follow the way the page was opened."""
    return HiroLeagueStatus.model_validate({**status, "admin_url": same_way(status["admin_url"], request)})


@router.get("/api/hiroleague")
async def hiroleague_status(request: Request) -> HiroLeagueStatus:
    return _status(link.status(), request)


@router.put("/api/hiroleague")
async def hiroleague_set_url(request: Request, body: UrlIn) -> HiroLeagueStatus:
    return _status(await link.set_url(body.url), request)


@router.put("/api/hiroleague/admin-url")
async def hiroleague_set_admin_url(request: Request, body: AdminUrlIn) -> HiroLeagueStatus:
    """Phase 7b: the address people open the core's admin at (the Edit links), e.g. http://hiro.local."""
    return _status(await link.set_admin_url(body.url), request)


@router.put("/api/hiroleague/site-name")
async def hiroleague_set_site_name(request: Request, body: SiteNameIn) -> SiteNameOut:
    """The app's own address (Phase 8), declared to the core: its Apps card opens it, and the core sends people back
    only there after signing them in. A name the core sets up on the LAN (sites.claim), no longer a typed URL
    (/api/hiroleague/site-url): a taken or wrong name is refused (400) and nothing changes."""
    claimed = await link.claim_site_name(body.label, body.kind)
    return SiteNameOut.model_validate({**claimed, "status": _status(claimed["status"], request)})


@router.post("/api/hiroleague/pair")
async def hiroleague_pair(request: Request, body: PairIn) -> HiroLeagueStatus:
    return _status(link.pair(body.code), request)


@router.post("/api/hiroleague/forget")
async def hiroleague_forget(request: Request) -> HiroLeagueStatus:
    return _status(link.forget(), request)


@router.post("/api/hiroleague/test")
async def hiroleague_test() -> HiroLeagueTest:
    return HiroLeagueTest.model_validate(await link.test())
