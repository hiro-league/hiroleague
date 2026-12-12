"""What each paired app is approved for (Permissions phase 8, "What an app is approved for: the design").

The owner approves an app at pairing: its address, its LAN name and port, and each thing it asks to do on its own
(its declaration's ``asks``, the SDK's ``approvals.py``). The approved items live on the app's record
(``extension_records.approved``, a JSON list of ``{permission, subject}``); what waits is never kept: it is what the
last declaration asks less what is approved, worked out when read.

``approved`` NULL is an app paired before approvals existed: approved for everything, until its first declaration
with ``asks``, which approves exactly what it asks (nobody gains or loses at the deploy). A declaration with no
``asks`` (a kit from before) changes nothing, so a rollback drops nothing. A newly paired app starts with ``[]``.

The approved ``hiro.tell`` item keeps the line the owner approved with it (its ask's ``why``): App status reads only
that line, so what enters Hiro's prompt is what the owner saw. A later declaration with another line waits for the
owner as a new ask; an item kept before lines were kept takes the app's line once, at its next declaration.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hiro_channel_sdk.approvals import (
    APPS_ASK,
    ASKABLE,
    HIRO_TELL,
    SITE_ADDRESS,
    SITE_NAME,
    WORDS,
    AppAsk,
    ApprovedItem,
)
from hiro_commons.sqlite import opened
from pydantic import ValidationError

from .db import db_path, ensure_db

log = logging.getLogger(__name__)

TABLE = "extension_records"
# What is approved with the app itself: a new subject replaces the approved one only when the owner says yes
IDENTITY = frozenset({SITE_ADDRESS, SITE_NAME})


@dataclass(frozen=True)
class Asked:
    """One thing an app's declaration asks: a permission, its subject, whether it is required, and why."""

    permission: str
    subject: str = ""
    required: bool = True
    why: str = ""
    to: str = ""  # the app asked, for an ask of another app (its subject is the method)

    @property
    def key(self) -> tuple[str, str]:
        return (self.permission, self.subject)

    @property
    def understood(self) -> bool:
        return self.permission in ASKABLE or self.permission in IDENTITY

    @property
    def words(self) -> str:
        return WORDS.get(self.permission, f"{self.permission} (not understood by this core)")


class Kept(ApprovedItem):
    """An approved item as the core keeps it on the app's record: ``hiro.tell`` keeps the line the owner approved with
    it (App status reads it). Never sent to the app: the wire carries the SDK's own items (:func:`on_the_wire`)."""

    why: str = ""


def kept(a: Asked) -> Kept:
    """The approved item for one ask: a ``hiro.tell`` keeps its line."""
    return Kept(permission=a.permission, subject=a.subject, why=a.why.strip() if a.permission == HIRO_TELL else "")


def approved_line(approved: list[ApprovedItem] | None) -> str | None:
    """The App status line the owner approved; None when the app isn't approved to tell Hiro, "" when no line was
    approved (an app approved for everything, from before approvals)."""
    if approved is None:
        return ""
    for i in approved:
        if i.permission == HIRO_TELL:
            return str(getattr(i, "why", "") or "")
    return None


def _line_changed(a: Asked, lines: dict[tuple[str, str], str]) -> bool:
    """A ``hiro.tell`` ask whose line isn't the one approved: it waits like a new ask. An item kept before lines were
    kept ("") takes the line at the next declaration instead (:func:`settled`)."""
    return a.permission == HIRO_TELL and bool(lines.get(a.key)) and a.why.strip() != lines[a.key]


def _lines(approved: list[ApprovedItem]) -> dict[tuple[str, str], str]:
    return {(i.permission, i.subject): str(getattr(i, "why", "") or "") for i in approved}


def with_lines(approved: list[ApprovedItem], items: list[Asked]) -> list[ApprovedItem]:
    """The approved items, a ``hiro.tell`` item with no line taking the line its ask has now (kept once, for an
    approval from before lines were kept, or one made at install)."""
    asks = {a.key: a for a in items}
    out: list[ApprovedItem] = []
    for i in approved:
        a = asks.get((i.permission, i.subject))
        if i.permission == HIRO_TELL and not getattr(i, "why", "") and a is not None and a.why.strip():
            out.append(kept(a))
        else:
            out.append(i)
    return out


@dataclass(frozen=True)
class Approval:
    """An app's approval as kept: the approved items (None: approved for everything) and the LAN name it asked for
    last and wasn't approved for ("" when none)."""

    approved: list[ApprovedItem] | None
    asked_claim: str = ""
    # The optional items the owner left off: answered, so they wait no more (until switched on)
    declined: frozenset[tuple[str, str]] = frozenset()


# ---------------------------------------------------------------------------
# Pure rules
# ---------------------------------------------------------------------------


def site_address(info: dict[str, Any]) -> str:
    """The address its card declares (offers.shows, kind "site"), "" when none."""
    offers = info.get("offers") if isinstance(info, dict) else None
    for item in (offers or {}).get("shows") or []:
        if isinstance(item, dict) and item.get("kind") == "site" and item.get("url"):
            return str(item["url"]).strip()
    return ""


def ask_items(ask: AppAsk) -> list[Asked]:
    """The items one ask of the declaration is approved as: one, or for an ask of another app one per method asked of
    it, each approved on its own (Ground B phase 11). An ask of another app that names no app or no method is left
    out, and said."""
    if ask.permission != APPS_ASK:
        return [Asked(ask.permission, "", ask.required, ask.why)]
    to = (ask.to or "").strip()
    methods = [m.strip() for m in ask.methods if m.strip()]
    if not to or not methods:
        log.warning("Approvals: an ask of another app that names no app or no method was left out", extra={"to": to})
        return []
    return [Asked(APPS_ASK, m, ask.required, ask.why, to) for m in dict.fromkeys(methods)]


def asked(info: dict[str, Any], claims: list[str]) -> list[Asked] | None:
    """What the declaration asks, with its address and its LAN names ("name:port", the claim it holds and the one it
    last asked for); None for a declaration with no ``asks`` (a kit from before)."""
    raw = info.get("asks") if isinstance(info, dict) else None
    if raw is None:
        return None
    items: list[Asked] = []
    for entry in raw:
        try:
            ask = AppAsk.model_validate(entry)
        except ValidationError as exc:  # one bad entry never refuses the connect: it is left out, and said once
            log.warning("Approvals: an ask the core can't read was left out", extra={"error": str(exc)})
            continue
        items += ask_items(ask)
    address = site_address(info)
    if address:
        items.append(Asked(SITE_ADDRESS, address, True, "Where HiroLeague sends people once they are signed in"))
    for claim in dict.fromkeys(c for c in claims if c):
        items.append(Asked(SITE_NAME, claim, True, "Its name on the home network"))
    return items


def covers(approved: list[ApprovedItem] | None, permission: str, subject: str = "") -> bool:
    """Whether the approved items let the app do this (None: approved for everything)."""
    if approved is None:
        return True
    return any(i.permission == permission and i.subject == subject for i in approved)


def waiting(items: list[Asked] | None, approved: list[ApprovedItem] | None,
            declined: frozenset[tuple[str, str]] = frozenset()) -> list[Asked]:
    """What the declaration asks that the owner hasn't answered: never for an app approved for everything. An
    optional item the owner left off was answered; a required one can't be left off (declining it removes the app). A
    ``hiro.tell`` ask with another line than the approved one waits too."""
    if items is None or approved is None:
        return []
    lines = _lines(approved)
    return [a for a in items if a.understood and (a.key not in lines or _line_changed(a, lines))
            and (a.required or a.key not in declined)]


def settled(items: list[Asked] | None, approved: list[ApprovedItem] | None) -> list[ApprovedItem] | None:
    """The approved items once a new declaration is kept: the first one with ``asks`` approves exactly what it asks;
    after that, what it no longer asks leaves at once, but an approved address or LAN name stays in use until the
    owner approves the new one. A declaration with no ``asks`` changes nothing. An approved ``hiro.tell`` with no line
    takes the line asked now, once (:func:`with_lines`); a different line never replaces an approved one here."""
    if items is None:
        return approved
    if approved is None:
        return [kept(a) for a in items if a.understood]
    approved = per_method(items, approved)
    keys = {a.key for a in items}
    return with_lines([i for i in approved if (i.permission, i.subject) in keys or i.permission in IDENTITY], items)


def per_method(items: list[Asked], approved: list[ApprovedItem]) -> list[ApprovedItem]:
    """An approval given for a whole app (``apps.ask`` with the app's name, before Ground B phase 11) carried over to
    each method the declaration now asks of that app, so nothing that runs stops at the upgrade. Settled at the app's
    first connect after it (:func:`keep`)."""
    whole = {i.subject for i in approved if i.permission == APPS_ASK}
    carried = [a for a in items if a.permission == APPS_ASK and a.to in whole and a.subject != a.to]
    if not carried:
        return approved
    have = {(i.permission, i.subject) for i in approved}
    return approved + [kept(a) for a in carried if a.key not in have]


def approve(items: list[Asked], approved: list[ApprovedItem] | None, chosen: set[tuple[str, str]]) -> list[ApprovedItem]:
    """The owner's yes: every required item asked, the optional ones in ``chosen``. A new address or LAN name
    replaces the approved one."""
    # An optional item left off is not approved, even if it was before: the switches say what is approved now
    new = [a for a in items if a.understood and (a.required or a.key in chosen)]
    out: list[ApprovedItem] = [kept(a) for a in new]  # a hiro.tell keeps the line the owner saw
    new_identity = {a.permission for a in new if a.permission in IDENTITY}
    # An address or LAN name the declaration no longer names stays in use until a new one of its kind is approved
    out += [i for i in (approved or []) if i.permission in IDENTITY and i.permission not in new_identity]
    return out


def required_waiting(items: list[Asked] | None, approved: list[ApprovedItem] | None) -> bool:
    """Whether a required item waits: declining it declines the app."""
    return any(a.required for a in waiting(items, approved))


def left_off(items: list[Asked], chosen: set[tuple[str, str]]) -> frozenset[tuple[str, str]]:
    """The optional items the owner's answer leaves off."""
    return frozenset(a.key for a in items if a.understood and not a.required and a.key not in chosen)


# ---------------------------------------------------------------------------
# Kept on the app's record
# ---------------------------------------------------------------------------


def _items(raw: str | None) -> list[ApprovedItem] | None:
    if raw is None:
        return None
    try:
        return [Kept.model_validate(i) for i in json.loads(raw or "[]")]
    except (json.JSONDecodeError, ValidationError) as exc:
        # A record the core can't read approves nothing new: it is said, and the owner approves again
        log.warning("Approvals: an app's approved items can't be read; it is approved for nothing",
                    extra={"error": str(exc)})
        return []


def read(workspace_path: Path, extension_id: str) -> Approval | None:
    """The app's approval, or None when it has no record."""
    ensure_db(workspace_path)
    with opened(str(db_path(workspace_path))) as conn:
        row = conn.execute(
            f"SELECT approved, asked_claim, declined FROM {TABLE} WHERE extension_id = ?", (extension_id,)
        ).fetchone()
    if row is None:
        return None
    declined = frozenset((i.permission, i.subject) for i in _items(row[2]) or [])
    return Approval(approved=_items(row[0]), asked_claim=row[1] or "", declined=declined)


def write(workspace_path: Path, extension_id: str, approved: list[ApprovedItem] | None) -> None:
    ensure_db(workspace_path)
    value = None if approved is None else json.dumps([i.model_dump() for i in approved])
    with opened(str(db_path(workspace_path))) as conn:
        conn.execute(f"UPDATE {TABLE} SET approved = ? WHERE extension_id = ?", (value, extension_id))
        conn.commit()


def set_declined(workspace_path: Path, extension_id: str, declined: frozenset[tuple[str, str]]) -> None:
    ensure_db(workspace_path)
    value = json.dumps([{"permission": p, "subject": s} for p, s in sorted(declined)])
    with opened(str(db_path(workspace_path))) as conn:
        conn.execute(f"UPDATE {TABLE} SET declined = ? WHERE extension_id = ?", (value, extension_id))
        conn.commit()


def set_asked_claim(workspace_path: Path, extension_id: str, claim: str) -> None:
    ensure_db(workspace_path)
    with opened(str(db_path(workspace_path))) as conn:
        conn.execute(f"UPDATE {TABLE} SET asked_claim = ? WHERE extension_id = ?", (claim, extension_id))
        conn.commit()


# ---------------------------------------------------------------------------
# Kept as a declaration is kept
# ---------------------------------------------------------------------------


def claims_of(workspace_path: Path, extension_id: str) -> list[str]:
    """The LAN name the app claimed itself, as "name:port". Not its extra names: the owner gives those through the
    core (tools/sites.py), so they are never the app's to ask."""
    from .site_names import list_claims

    # Fix: an extra name the owner added (homehiro.local, reports.local) counted as a new ask, and waited for the
    # owner's approval of a name the owner had just given
    return [f"{c.name}:{c.port}" for c in list_claims(workspace_path) if c.extension_id == extension_id and not c.extra]


def asked_now(workspace_path: Path, extension_id: str, info: dict[str, Any], approval: Approval) -> list[Asked] | None:
    """What the app asks now: its declaration, its address, the LAN name it holds and the one it last asked for."""
    claims = claims_of(workspace_path, extension_id) + ([approval.asked_claim] if approval.asked_claim else [])
    return asked(info, claims)


def keep(workspace_path: Path, extension_id: str, info: dict[str, Any], *, new: bool = False) -> None:
    """A declaration was kept (a connect, pairing again, the Uses page's refresh): its approval follows it. A newly
    paired app is approved for nothing until the owner answers."""
    if new:
        write(workspace_path, extension_id, [])
        return
    approval = read(workspace_path, extension_id)
    if approval is None:
        return
    after = settled(asked_now(workspace_path, extension_id, info, approval), approval.approved)
    if after != approval.approved:
        write(workspace_path, extension_id, after)
        if approval.approved is None:
            log.info("Approvals: an app from before approvals is approved for what it first declared",
                     extra={"extension_id": extension_id, "items": len(after or [])})


def on_the_wire(workspace_path: Path, extension_id: str, info: dict[str, Any]) -> dict[str, Any]:
    """What the app is approved for and what waits, as the welcome and approval.changed carry it."""
    from hiro_channel_sdk.approvals import Approval as WireApproval

    approval = read(workspace_path, extension_id) or Approval(approved=None)
    items = asked_now(workspace_path, extension_id, info, approval)
    wire = WireApproval(
        # The SDK's own items: the line kept with hiro.tell is the core's, never the app's
        approved=None if approval.approved is None
        else [ApprovedItem(permission=i.permission, subject=i.subject) for i in approval.approved],
        waiting=[ApprovedItem(permission=a.permission, subject=a.subject)
                 for a in waiting(items, approval.approved, approval.declined)],
    )
    return wire.model_dump(mode="json")


# ---------------------------------------------------------------------------
# The owner's view and answer (the Extensions page, `hiro extension approve`)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ItemView:
    """One item on the owner's sheet: what it is, in words, and where it stands."""

    permission: str
    subject: str
    words: str
    required: bool
    why: str
    approved: bool
    waiting: bool
    understood: bool
    to: str = ""  # the app asked, for an ask of another app
    method_name: str = ""  # the method's name as the asked app offers it ("" when unknown)


@dataclass(frozen=True)
class AppApproval:
    """An app's approval as the owner sees it. ``pending``: never answered (nothing approved, something asked)."""

    extension_id: str
    name: str
    approved_for_everything: bool
    pending: bool
    items: list[ItemView]

    @property
    def waits(self) -> bool:
        return any(i.waiting for i in self.items)


def view(workspace_path: Path, extension_id: str) -> AppApproval | None:
    """What the app asks, what is approved and what waits; None when the app isn't paired."""
    from .extensions import get_paired_extension

    record = get_paired_extension(workspace_path, extension_id)
    approval = read(workspace_path, extension_id)
    if record is None or approval is None:
        return None
    items = asked_now(workspace_path, extension_id, record.info, approval) or []
    waits = {a.key for a in waiting(items, approval.approved, approval.declined)}
    lines = _lines(approval.approved or [])
    names = _offered_names(workspace_path, {a.to for a in items if a.to})
    out = [
        # A hiro.tell with a new line shows as asked, not approved: the new line is what the owner answers
        ItemView(a.permission, a.subject, a.words, a.required, a.why,
                 covers(approval.approved, a.permission, a.subject) and not _line_changed(a, lines),
                 a.key in waits, a.understood, a.to, names.get((a.to, a.subject), ""))
        for a in items
    ]
    return AppApproval(
        extension_id=extension_id,
        name=record.name,
        approved_for_everything=approval.approved is None,
        pending=approval.approved == [] and bool(waits),
        items=out,
    )


def _offered_names(workspace_path: Path, apps: set[str]) -> dict[tuple[str, str], str]:
    """(app, method) -> the method's name as that app offers it (``offers.knows`` / ``can_do``), for the owner's
    switches; an app not paired, or a method it doesn't name, has none."""
    if not apps:
        return {}
    from .extensions import list_paired_extensions

    names: dict[tuple[str, str], str] = {}
    for record in list_paired_extensions(workspace_path):
        if record.name not in apps:
            continue
        offers = record.info.get("offers") if isinstance(record.info, dict) else None
        for slot in ("knows", "can_do"):
            for item in (offers or {}).get(slot) or []:
                if isinstance(item, dict) and item.get("method") and item.get("name"):
                    names[(record.name, str(item["method"]))] = str(item["name"])
    return names


def approve_app(
    workspace_path: Path, extension_id: str, chosen: set[tuple[str, str]] | None = None
) -> tuple[list[ApprovedItem], list[str]]:
    """The owner's yes: every required item, the optional ones in ``chosen`` (None: every optional one too). Returns
    the approved items and the LAN names ("name:port") newly approved, which the core then claims for the app."""
    from .extensions import get_paired_extension

    record = get_paired_extension(workspace_path, extension_id)
    approval = read(workspace_path, extension_id)
    if record is None or approval is None:
        raise LookupError("That app isn't paired any more.")
    items = asked_now(workspace_path, extension_id, record.info, approval) or []
    picked = {a.key for a in items if not a.required} if chosen is None else chosen
    before = {(i.permission, i.subject) for i in (approval.approved or [])}
    after = approve(items, approval.approved, picked)
    write(workspace_path, extension_id, after)
    set_declined(workspace_path, extension_id, left_off(items, picked))
    claims = [i.subject for i in after if i.permission == SITE_NAME and (i.permission, i.subject) not in before]
    if claims and approval.asked_claim in claims:
        set_asked_claim(workspace_path, extension_id, "")
    return after, claims
