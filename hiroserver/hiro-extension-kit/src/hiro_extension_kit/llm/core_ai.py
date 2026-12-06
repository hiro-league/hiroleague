"""What the HiroLeague core says about its AI (Phase 7a): its AI profiles, and which one each of the app's uses asks
with (the core's `ai.profiles`). The app's pickers list these and
Settings → AI from HiroLeague shows them.

The list is read through the link (hiroleague.link) when the core says `resource.changed` for `ai.profiles`, when the
link connects and in its slow round (follow.py; the `core-ai` worker follows it), and when a page asks for it and the
last read is older than FRESH. It is kept in memory and in the link's settings store (`link.settings`, CACHE_KEY,
with when it was read: the app's database, or the store an app with its own hands the link, CodeHiro's reports.db),
so while the core is down, or after a restart without it, the pickers still list the last profiles it sent, with when
that was. A read that fails keeps the last list and says why.

The core's answer is read loosely (`parse`, pure): a field it leaves out is left empty here, never a failure, so the
two sides can grow apart a little without breaking the pickers.

`usage` reads back what every asker's questions used, per hour (the core's `ai.usage`): CodeHiro's Claude usage page
shows the apps' asks on the plan from it. `plans` reads whether each plan tool's sign-in works and when it ends (the
core's `ai.plans`): NetHiro's System health checks it.

Picking a use's profile is done for the person signed in (`set_use`'s `signed_in`, Permissions phase 8): the core
answers by their rights, and its no comes back as the kit's error for it, in its words (errors.refusal).
"""

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from hiro_channel_sdk import ExtensionRequestError
from hiro_channel_sdk.constants import (
    METHOD_AI_PLANS,
    METHOD_AI_PROFILES,
    METHOD_AI_USAGE,
    METHOD_AI_USES_SET,
    RESOURCE_AI_PROFILES,
)
from pydantic import BaseModel

from .. import identity
from .. import calls
from ..errors import Invalid, Unavailable, failed, refusal
from hiro_channel_sdk.workers import Worker
from ..hiroleague import as_person, link
from ..extension import ext

log = identity.logger("llm")

CACHE_KEY = "core_ai_profiles"  # the last list read, as JSON {"answer", "fetched_at"} (the link's settings)
FRESH = timedelta(seconds=30)  # a page's read asks the core again when the last read is older
TIMEOUT = 10.0  # seconds the core may take to answer
IMPORTED = "hh-"  # the core's import (`hiro ai import-homehiro`) kept HomeHiro's old profile ids as hh-<id>

Kind = Literal["api", "local", "plan"]
Need = Literal["pictures", "sound", "json"]


def _no_core() -> str:
    return f"{identity.app().title} isn't connected to HiroLeague (Settings → HiroLeague)"


class CoreAiProfile(BaseModel):
    """One of the core's AI profiles, as the app's pickers show it."""

    id: str
    name: str
    kind: Kind  # api: paid per question; local: a server in the house; plan: a tool signed in with a plan
    provider: str  # as people read it: "Google", "Codex", "PC LM Studio"
    model: str  # as people read it
    model_id: str  # the core's `provider:model`
    sent_to: str  # where a question (and its pictures) goes
    budget: str | None = None  # the core's own words for its limit, when it sends them
    max_cost_day: float | None = None  # API: USD a day (the home's day)
    max_per_hour: int | None = None  # plan and local: asks an hour
    at_once: int = 1
    fallback_id: str | None = None
    chain: list[str] = []  # the profile, then its fallbacks, as the core walks them
    spent_today: float | None = None  # USD
    asks_today: int | None = None
    this_hour: int | None = None  # asks in this clock hour


class CoreAiUse(BaseModel):
    """One of the app's uses (the app's Extension.uses), and the core's profile it asks with now."""

    id: str  # ask, wakeword, sites, write, study
    name: str
    needs: list[Need]
    pictures_up_to: int | None = None  # when one ask carries more than one picture
    profile_id: str | None = None  # None: the core has no profile for it yet
    chain: list[str] = []  # what it tries, in order (the profile's chain)


class CoreAi(BaseModel):
    """What the app knows of the core's AI. `reachable` False: the last list read (`fetched_at`), and why it's old."""

    reachable: bool
    fetched_at: datetime | None  # when the list was read; None: never
    error: str | None = None  # why it couldn't be read now
    core: str | None = None  # the core's name and version, while connected
    profiles: list[CoreAiProfile]
    uses: list[CoreAiUse]


# --- reading the core's answer (pure) ---


def _text(d: dict, *keys: str) -> str:
    for k in keys:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def _number(d: dict, *keys: str) -> float | None:
    for k in keys:
        v = d.get(k)
        if isinstance(v, int | float) and not isinstance(v, bool):
            return float(v)
    return None


def _whole(d: dict, *keys: str) -> int | None:
    v = _number(d, *keys)
    return None if v is None else int(v)


def _kind(raw: Any) -> Kind:
    return raw if raw in ("api", "local", "plan") else "api"


def _sent_to(kind: Kind, provider: str) -> str:
    return f"{provider}, in the house" if kind == "local" else provider


def _profile(d: dict) -> CoreAiProfile | None:
    pid = _text(d, "id", "profile_id")
    if not pid:
        return None
    model_id = _text(d, "model", "model_id")
    provider = _text(d, "provider_label", "provider_name", "provider") or model_id.split(":", 1)[0]
    kind = _kind(d.get("kind"))
    today = d.get("today") if isinstance(d.get("today"), dict) else {}
    fallback = _text(d, "fallback", "fallback_id") or None
    # The core sends `fallback_chain` (the fallbacks only, in order); the chain here starts with the profile itself.
    after = d.get("fallback_chain") or d.get("chain") or []
    chain = [pid, *[str(x) for x in after if isinstance(x, str) and x != pid]]
    if len(chain) == 1 and fallback:
        chain.append(fallback)
    # The core sends its limits as a `budget` object and their words as `budget_hint`.
    raw_budget = d.get("budget")
    limits = raw_budget if isinstance(raw_budget, dict) else d
    hint = _text(d, "budget_hint") or (raw_budget if isinstance(raw_budget, str) else "")
    return CoreAiProfile(
        id=pid, name=_text(d, "label", "name") or pid, kind=kind, provider=provider,
        model=_text(d, "model_label", "model_name") or model_id.split(":", 1)[-1], model_id=model_id,
        sent_to=_text(d, "sent_to") or _sent_to(kind, provider),
        budget=hint.strip() or None,
        max_cost_day=_number(limits, "max_cost_day"), max_per_hour=_whole(limits, "max_per_hour"),
        at_once=_whole(limits, "at_once") or 1, fallback_id=fallback, chain=chain,
        spent_today=_number(today, "cost", "spent") if today else _number(d, "spent_today", "cost_today"),
        asks_today=_whole(today, "asks") if today else _whole(d, "asks_today"),
        this_hour=_whole(today, "this_hour", "hour") if today else _whole(d, "this_hour"))


def _use_map(raw: Any) -> dict[str, str | None]:
    """The core's use → profile map: {"home:ask": id} or {"ask": id}, or a list of {use, profile_id}."""
    pairs: list[tuple[Any, Any]] = []
    if isinstance(raw, dict):
        pairs = list(raw.items())
    elif isinstance(raw, list):
        pairs = [(x.get("use") or x.get("id"), x.get("profile_id") or x.get("profile")) for x in raw if isinstance(x, dict)]
    out: dict[str, str | None] = {}
    for key, pid in pairs:
        if isinstance(key, str):
            out[key.split(":", 1)[-1]] = pid if isinstance(pid, str) and pid else None
    return out


def parse(answer: Any) -> tuple[list[CoreAiProfile], dict[str, str | None]]:
    """The core's `ai.profiles` answer: its profiles (those without an id left out) and the use → profile map."""
    if not isinstance(answer, dict):
        return [], {}
    raw = answer.get("profiles")
    rows = raw.values() if isinstance(raw, dict) else raw if isinstance(raw, list) else []
    profiles = [p for d in rows if isinstance(d, dict) and (p := _profile(d))]
    return profiles, _use_map(answer.get("uses"))


def uses_of(profiles: list[CoreAiProfile], uses: dict[str, str | None]) -> list[CoreAiUse]:
    """the app's declared uses (the app's Extension.uses), each with the core's profile and what it tries."""
    by_id = {p.id: p for p in profiles}
    out = []
    for u in ext().uses:
        needs: list[Need] = [*(["pictures"] if u.pictures else []), *(["sound"] if u.sound else []),
                             *(["json"] if u.json_answer else [])]
        pid = uses.get(u.id)
        out.append(CoreAiUse(id=u.id, name=u.name, needs=needs, pictures_up_to=u.pictures if u.pictures > 1 else None,
                             profile_id=pid, chain=by_id[pid].chain if pid in by_id else ([pid] if pid else [])))
    return out


# --- the cache ---


@dataclass
class Known:
    answer: dict[str, Any] = field(default_factory=dict)  # the core's last answer, as it came
    fetched_at: datetime | None = None
    error: str | None = None
    loaded: bool = False  # read back from the link's settings once


_known = Known()
_lock: asyncio.Lock | None = None


def _load() -> None:
    """The kept list, read back once (in a thread: the store is a database)."""
    if _known.loaded:
        return
    _known.loaded = True
    raw = link.settings.get(CACHE_KEY)
    if not raw:
        return
    try:
        kept = json.loads(raw)
        _known.answer = kept["answer"] if isinstance(kept.get("answer"), dict) else {}
        _known.fetched_at = datetime.fromisoformat(kept["fetched_at"])
    except (ValueError, KeyError, TypeError, AttributeError) as exc:  # a broken copy: read again from the core
        log.warning("AI from HiroLeague: the kept list of profiles can't be read (%s); it is read again", exc)
        _known.answer, _known.fetched_at = {}, None


def _keep(answer: dict[str, Any], at: datetime) -> None:
    link.settings.put(CACHE_KEY, json.dumps({"answer": answer, "fetched_at": at.isoformat()}))


async def refresh() -> None:
    """Ask the core for its profiles now; on a failure keep the last list and say why (`Known.error`)."""
    global _lock
    _lock = _lock or asyncio.Lock()
    async with _lock:
        await asyncio.to_thread(_load)
        client = link.client
        if not client.connected:
            _known.error = _no_core()
            return
        started = calls.start()
        try:
            answer = await client.request(METHOD_AI_PROFILES, {}, timeout=TIMEOUT)
        except ExtensionRequestError as exc:
            _known.error = f"HiroLeague didn't send its AI profiles ({exc.code}): {exc.message}"
            log.warning("AI from HiroLeague: %s", _known.error)
            return
        calls.done(log, f"HiroLeague: {METHOD_AI_PROFILES}", started, timeout=TIMEOUT)
        at = datetime.now(UTC)
        _known.answer, _known.fetched_at, _known.error = answer if isinstance(answer, dict) else {}, at, None
        try:
            await asyncio.to_thread(_keep, _known.answer, at)
        except Exception as exc:  # the list read counts more than its copy (backend guide, section 5.7)
            failed(log, "AI from HiroLeague: keeping the list of profiles", exc)


async def read() -> CoreAi:
    """What the pickers and Settings show: read again when older than FRESH, else the last list."""
    await asyncio.to_thread(_load)
    if not link.client.connected:
        _known.error = _no_core()  # the last list, as it was
    elif not _known.fetched_at or datetime.now(UTC) - _known.fetched_at > FRESH or _known.error:
        await refresh()
    profiles, uses = parse(_known.answer)
    status = link.status()
    core = status.get("core") or {}
    return CoreAi(reachable=_known.error is None and link.client.connected, fetched_at=_known.fetched_at,
                  error=_known.error, core=f"{core.get('name') or 'HiroLeague'} {core.get('version') or ''}".strip() if core else None,
                  profiles=profiles, uses=uses_of(profiles, uses))


async def set_use(use: str, profile_id: str | None, *, signed_in: str | None) -> None:
    """Phase 7b: pick the profile one of the app's uses asks with, saved in the core's ai.uses (`ai.uses.set`), for
    the person signed in (`signed_in`: their proof, `request.state.core_token`; their roles need Profiles: change in
    HiroLeague); the list is read again so the page shows it."""
    if not link.client.connected:
        raise Unavailable(_no_core())
    params = as_person({"use": use, "profile": profile_id}, signed_in)
    try:
        await link.client.request(METHOD_AI_USES_SET, params, timeout=TIMEOUT)
    except ExtensionRequestError as exc:
        if (refused := refusal(exc)) is not None:
            raise refused from exc
        raise Invalid(f"Not saved in HiroLeague: {exc.message}") from exc
    await refresh()


class CoreAiUsageRow(BaseModel):
    """One hour of one asker's questions of one use and model, as the core counted them (`ai.usage`)."""

    hour: datetime  # the UTC hour it starts
    source: str  # the asker: an app's core name (`study`), or `hiro` for the core's own jobs
    use: str
    provider: str
    model: str
    billing: str  # api: paid per question; plan: a tool signed in with a plan; local: a server in the house
    result: str  # ok, fell back, failed
    requests: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float = 0.0  # what an API key was billed
    estimate: float = 0.0  # what a plan's questions would cost on an API key
    unpriced: int = 0  # answered questions with no price


USAGE_TIMEOUT = 30.0  # seconds: a span of weeks is a few thousand rows


async def usage(start: datetime, end: datetime, *, billing: str | None = None) -> list[CoreAiUsageRow]:
    """Every asker's questions in the hours that overlap [start, end), one billing when named (the core's
    `ai.usage`; at most 93 days). Raises Unavailable while the core is away or doesn't answer it (one older than
    the method), Invalid when it refuses the span."""
    if not link.client.connected:
        raise Unavailable(_no_core())
    params: dict[str, Any] = {"start": start.astimezone(UTC).isoformat(), "end": end.astimezone(UTC).isoformat()}
    if billing:
        params["billing"] = billing
    started = calls.start()
    try:
        answer = await link.client.request(METHOD_AI_USAGE, params, timeout=USAGE_TIMEOUT)
    except ExtensionRequestError as exc:
        if exc.code == "invalid":
            raise Invalid(f"HiroLeague refused the span: {exc.message}") from exc
        if exc.code == "method_not_found":
            raise Unavailable("HiroLeague doesn't say its AI usage yet: it needs an update") from exc
        raise Unavailable(f"HiroLeague didn't answer for its AI usage ({exc.code})") from exc
    calls.done(log, f"HiroLeague: {METHOD_AI_USAGE}", started, timeout=USAGE_TIMEOUT)
    rows = answer.get("rows") if isinstance(answer, dict) else None
    out: list[CoreAiUsageRow] = []
    for raw in rows if isinstance(rows, list) else []:
        try:
            out.append(CoreAiUsageRow.model_validate(raw))
        except ValueError:  # pydantic's ValidationError: a row this kit can't read is left out, and said
            log.warning("HiroLeague: an AI usage row this app can't read was left out", extra={"row": str(raw)[:200]})
    return out


class CorePlanTool(BaseModel):
    """One plan tool's sign-in as the core says it (`ai.plans`): Claude Code, Codex."""

    id: str  # the core's provider id: claude_code, codex
    name: str
    signed_in: bool = False
    problem: str | None = None  # why its status can't be read (not installed)
    ends_at: datetime | None = None  # when its sign-in ends by itself
    attention: bool = False  # ends within warn_days, signed out, or its asks fail to sign in
    warn_days: int = 3
    failing_since: datetime | None = None  # its asks fail to sign in (expired, signed out) since then
    failing_error: str | None = None  # the first failed ask's words


PLANS_TIMEOUT = 50.0  # seconds: the core may run each tool's status command (up to 20 s each)


async def plans() -> list[CorePlanTool]:
    """Each plan tool's sign-in (the core's `ai.plans`). Raises Unavailable while the core is away or doesn't answer
    it (one older than the method)."""
    if not link.client.connected:
        raise Unavailable(_no_core())
    started = calls.start()
    try:
        answer = await link.client.request(METHOD_AI_PLANS, {}, timeout=PLANS_TIMEOUT)
    except ExtensionRequestError as exc:
        if exc.code == "method_not_found":
            raise Unavailable("HiroLeague doesn't say its plan tools' sign-ins yet: it needs an update") from exc
        raise Unavailable(f"HiroLeague didn't answer for its plan tools ({exc.code})") from exc
    calls.done(log, f"HiroLeague: {METHOD_AI_PLANS}", started, timeout=PLANS_TIMEOUT)
    tools = answer.get("tools") if isinstance(answer, dict) else None
    out: list[CorePlanTool] = []
    for raw in tools if isinstance(tools, list) else []:
        try:
            out.append(CorePlanTool.model_validate(raw))
        except ValueError:  # pydantic's ValidationError: a tool this kit can't read is left out, and said
            log.warning("HiroLeague: a plan tool this app can't read was left out", extra={"tool": str(raw)[:200]})
    return out


def _profile_ids() -> set[str] | None:
    """The ids the core listed last; None when it never sent a list (nothing to check against)."""
    _load()
    if _known.fetched_at is None:
        return None
    return {p.id for p in parse(_known.answer)[0]}


def resolve(profile_id: str) -> str:
    """The core's id for a profile a copy saved: as it is, or as the core's import renamed HomeHiro's own (hh-<id>)."""
    ids = _profile_ids()
    if ids is None or profile_id in ids or f"{IMPORTED}{profile_id}" not in ids:
        return profile_id
    return f"{IMPORTED}{profile_id}"


async def resolved(profile_id: str) -> str:
    """`resolve`, from the event loop: the kept list is read from the link's settings in a thread first."""
    await asyncio.to_thread(_load)
    return resolve(profile_id)


def exists(profile_id: str) -> bool:
    """For settings checks (a copy's profile still there?): True while no list is known (the core decides then)."""
    ids = _profile_ids()
    return ids is None or resolve(profile_id) in ids


def name_of(profile_id: str | None) -> str | None:
    """A profile's name as the core last listed it."""
    if not profile_id:
        return None
    return next((p.name for p in parse(_known.answer)[0] if p.id == profile_id), None)


class CoreAiReader(Worker):
    """Keeps the core's profiles: the link reads them again when the core says they changed, when it connects, and in
    its slow round (follow.py). A read that fails keeps the last list."""

    name = "core-ai"

    def __init__(self) -> None:
        super().__init__()
        self._unfollow: Callable[[], None] | None = None

    def on_start(self) -> None:
        self._unfollow = link.follow(RESOURCE_AI_PROFILES, refresh)

    def on_stop(self) -> None:
        if self._unfollow:
            self._unfollow()
            self._unfollow = None


reader = CoreAiReader()
