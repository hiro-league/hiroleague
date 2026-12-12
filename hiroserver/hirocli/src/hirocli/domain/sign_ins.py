"""Ending sign-ins: one action for a person's, a phone's or an app's (Ground B phase 11).

A grant is one person's sign-in on one admin browser, one phone or one app. It has no table of its own: it is the rows
the core keeps for it, each naming its person and its phone or app: the admin's sessions (``admin_sessions``), the
person's proofs given to apps (``person_tokens``) and the paired phones (``devices``). Ending a grant deletes those rows
in one write, so every proof of it stops working in the same moment; then the gateway hears the phone list without the
phones (it closes them now) and the apps hear the people changed (``resource.changed`` with the person's id), so each
drops the sessions whose proof the core no longer holds (the kit's ``sign_in.held``).

Who ends what:
- removing a person: their admin sessions, their proofs and their phones (``people.remove_person``, in the same write
  as the person);
- a new password with "Sign them out of their other browsers and apps" ticked: their admin sessions but the browser
  that sets it, and their proofs; never their phones, which sign in with their own key;
- taking a sign-in away: the same, always;
- removing a phone: that phone;
- removing an app: every proof it held.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from hiro_commons.sqlite import opened

from .db import db_path, ensure_db
from .events import DomainEvent, DomainEventType, get_domain_event_bus


@dataclass(frozen=True)
class Ended:
    """How many rows of each kind went."""

    sessions: int = 0
    proofs: int = 0
    phones: int = 0

    @property
    def any(self) -> bool:
        return bool(self.sessions or self.proofs or self.phones)


def end_in(conn: sqlite3.Connection, *, person_id: str | None = None, device_id: str | None = None,
           extension_id: str | None = None, phones: bool = False, keep_session: str | None = None) -> Ended:
    """End the grants named, inside the caller's open write (it commits): a person's admin sessions and proofs (their
    phones too with ``phones``; the session whose hash is ``keep_session`` stays), one phone, or every proof an app
    holds. Exactly one of ``person_id``, ``device_id``, ``extension_id``."""
    if sum(x is not None for x in (person_id, device_id, extension_id)) != 1:
        raise ValueError("end_in ends one person's, one phone's or one app's sign-ins")
    if device_id is not None:
        return Ended(phones=_count(conn.execute("DELETE FROM devices WHERE device_id = ?", (device_id,))))
    if extension_id is not None:
        return Ended(proofs=_count(conn.execute("DELETE FROM person_tokens WHERE extension_id = ?", (extension_id,))))
    sessions = conn.execute("DELETE FROM admin_sessions WHERE person_id = ? AND token_hash != ?",
                            (person_id, keep_session or ""))
    proofs = conn.execute("DELETE FROM person_tokens WHERE person_id = ?", (person_id,))
    gone = conn.execute("DELETE FROM devices WHERE person_id = ?", (person_id,)) if phones else None
    return Ended(_count(sessions), _count(proofs), _count(gone) if gone is not None else 0)


def told(workspace_path: Path, ended: Ended, *, person_id: str | None = None, what: str = "sign_ins_ended") -> None:
    """After the write: the gateway hears the phone list when a phone went, the apps hear the person changed when a
    session or a proof went (an app away settles it at its next connect)."""
    bus = get_domain_event_bus()
    if ended.phones:
        bus.publish(DomainEvent(type=DomainEventType.DEVICES_CHANGED, workspace_path=workspace_path, payload={}))
    if ended.sessions or ended.proofs:
        payload = {"what": what, **({"person_id": person_id} if person_id else {})}
        bus.publish(DomainEvent(type=DomainEventType.PEOPLE_CHANGED, workspace_path=workspace_path, payload=payload))


def end(workspace_path: Path, *, person_id: str | None = None, device_id: str | None = None,
        extension_id: str | None = None, phones: bool = False, keep_session: str | None = None) -> Ended:
    """End the grants named (:func:`end_in`) in one write of their own, and tell the gateway and the apps."""
    from .pairing import device_writes

    ensure_db(workspace_path)
    with device_writes, opened(db_path(workspace_path)) as conn:
        ended = end_in(conn, person_id=person_id, device_id=device_id, extension_id=extension_id, phones=phones,
                       keep_session=keep_session)
        conn.commit()
    told(workspace_path, ended, person_id=person_id)
    return ended


def _count(cursor: sqlite3.Cursor) -> int:
    return max(cursor.rowcount, 0)
