"""An app's session lives only while the core holds the person's proof it keeps (Ground B phase 11).

Each session keeps the proof the core gave at sign-in (`WebSession.core_token`). When the core ends a person's
sign-ins (the person removed, a new password with "Sign them out of their other browsers and apps", a sign-in taken
away, the app's grant ended), their proofs end there, and the app learns it from the core's own record: it asks
`sign_in.held` with the hashes of its sessions' proofs, and drops each session whose proof the core no longer holds.
A session that keeps no proof (signed in through a core from before proofs) ends too: that person signs in once more.

Asked when the core says the people changed, at each connect and in the link's slow round: the family copy's follow
(family.py) runs it after each read. Asking counts as using the proofs held, so a person who uses only the app's own
pages stays signed in past 90 days. The core away, or its error, drops nothing: the sessions stay as they are until
the next ask.
"""

import hashlib

from hiro_channel_sdk.constants import METHOD_SIGN_IN_HELD
from sqlmodel import Session, col, delete, select

from .. import calls, identity
from ..db import run_db
from ..errors import OutsideError, translate
from ..extension import ext
from ..hiroleague import link
from .models import WebSession

log = identity.logger("users")

TIMEOUT = 15.0  # seconds for the core's answer


class SignInsError(OutsideError):
    """The core's answer about the app's sign-ins can't be had or read."""


def proof_hash(core_token: str) -> str:
    """A proof as the core keeps it: its SHA-256 (hirocli person_tokens.py)."""
    return hashlib.sha256(core_token.encode()).hexdigest()


def _kept(session: Session) -> list[tuple[str, str | None]]:
    """Each session's id with its proof's hash (None: it keeps none)."""
    return [(s.id, proof_hash(s.core_token) if s.core_token else None) for s in session.exec(select(WebSession))]


def _drop(session: Session, ids: list[str]) -> None:
    session.exec(delete(WebSession).where(col(WebSession.id).in_(ids)))
    session.commit()


async def drop_ended() -> int:
    """Ask the core which of the sessions' proofs it still holds, and drop the sessions of the others; how many
    went. Nothing is asked with sign-in off or the core away."""
    if not ext().auth or not link.client.connected:
        return 0
    kept = await run_db(_kept)
    if not kept:
        return 0
    hashes = sorted({h for _, h in kept if h})
    held: set[str] = set()
    if hashes:
        started = calls.start()
        answer = await link.client.request(METHOD_SIGN_IN_HELD, {"hashes": hashes}, timeout=TIMEOUT)
        calls.done(log, f"HiroLeague: {METHOD_SIGN_IN_HELD}", started, timeout=TIMEOUT)
        with translate(SignInsError, "HiroLeague's answer about the app's sign-ins can't be read"):
            held = {str(h) for h in answer["held"]}
    ended = [sid for sid, h in kept if h is None or h not in held]
    if ended:
        await run_db(_drop, ended)
        log.info("Users: %d session(s) signed out here: HiroLeague no longer holds their sign-in", len(ended),
                 extra={"ended": len(ended), "kept": len(kept) - len(ended)})
    return len(ended)
