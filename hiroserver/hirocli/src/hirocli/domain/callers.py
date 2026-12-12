"""Who a call into the core is for, and the one check of what they may do (Ground B phase 11).

Every call names its caller once, where it comes in, and no code fills one in as the owner:

- **a person** through the admin (their session) or a phone (the phone's person);
- **an app** on its own, or **an app for a person** whose proof it sent;
- **Hiro for the person chatting** (``tools/rights.py``'s ``Acting``, kept as it is: the Mind B plan builds on it);
- **the owner at this machine**: the control port, after its token check, and the ``hiro`` command's own process;
- **the core itself**: the core's own work (installing a channel, a setup check, a background job);
- **the owner before setup**: any way in while the family list is empty, made only by :func:`before_setup`.

A call with no caller is refused (:class:`NoCaller`). The rights check (:func:`reach`) is the one answer for a caller
and a right, on the SDK's ``reach``: the owner-only rule, a feature switched off, a feature's action over the person's
roles. The caller rides a context variable while its call runs (:func:`acting`), so a tool deep in a call reads it
(:func:`current`, :func:`require`) instead of guessing.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final

from hiro_channel_sdk.access import Reach
from hiro_channel_sdk.access import reach as sdk_reach
from hiro_channel_sdk.approvals import OWNER_ONLY

if TYPE_CHECKING:
    from .people import Person

PERSON: Final = "person"  # a person through the admin or a phone
APP: Final = "app"  # an app on its own
APP_FOR_PERSON: Final = "app_for_person"  # an app for a person whose proof it sent
HIRO: Final = "hiro"  # Hiro for the person chatting
OWNER_HERE: Final = "owner_here"  # the owner at this machine: the control port, the hiro command
CORE: Final = "core"  # the core itself
OWNER_BEFORE_SETUP: Final = "owner_before_setup"  # anyone, while the family list is empty

# The kinds that are owner-grade by themselves, with no person's roles to read
OWNER_GRADE: Final = frozenset({OWNER_HERE, CORE, OWNER_BEFORE_SETUP})

__all__ = ["OWNER_ONLY"]  # the one owner-only right, the SDK's (approvals.OWNER_ONLY)


@dataclass(frozen=True)
class Caller:
    """Who a call is for: its kind, and the person (with their roles) or the app it names. Never empty."""

    kind: str
    person_id: str = ""
    name: str = ""
    owner: bool = False  # the person holds Owner
    roles: Mapping[str, list[str]] = field(default_factory=dict)  # each role the person holds, with its keys here
    app: str = ""  # the app's extension id, for an app's ask
    user_id: int | None = None  # the person's chat user, for a phone's request

    @property
    def owner_grade(self) -> bool:
        """Whether every right is this caller's: an owner, the owner at this machine, the core, before setup."""
        return self.kind in OWNER_GRADE or (self.owner and self.kind != APP)

    def said(self) -> str:
        """Who it is, for a log line or a refusal."""
        return {
            OWNER_HERE: "the owner at this machine",
            CORE: "the core itself",
            OWNER_BEFORE_SETUP: "the owner before setup",
            APP: f"the app {self.app}",
        }.get(self.kind, self.name or self.person_id or "someone")


class NoCaller(Exception):
    """A call that names nobody, or a caller this call can't take: refused, never run as the owner."""

    def __init__(self, words: str) -> None:
        super().__init__(words)
        self.words = words


OWNER_AT_THIS_MACHINE: Final = Caller(OWNER_HERE)
CORE_ITSELF: Final = Caller(CORE)


def before_setup(workspace_path: Path) -> Caller | None:
    """The owner before setup, the one place it is made: only while the family list is empty. With one person in it,
    None: the call then names its person, or is refused."""
    from .people import list_people

    return Caller(OWNER_BEFORE_SETUP, name="the owner") if not list_people(workspace_path) else None


def of_person(workspace_path: Path, person: Person, *, kind: str = PERSON, app: str = "",
              user_id: int | None = None) -> Caller:
    """A person as a caller, with each role they hold and its keys in the core (blocking: reads the roles)."""
    from .access import admin_access
    from .people import OWNER_ROLE

    roles = dict(admin_access(workspace_path, person.role_ids).roles)
    return Caller(kind, person.person_id, person.name, OWNER_ROLE in person.role_ids, roles, app, user_id)


def of_app(extension_id: str) -> Caller:
    return Caller(APP, app=extension_id)


# ---------------------------------------------------------------------------
# The caller of the call running now
# ---------------------------------------------------------------------------

_CURRENT: ContextVar[Caller | None] = ContextVar("hiro_caller", default=None)


def current() -> Caller | None:
    """The caller of the call running now; None outside any call (a call that names nobody)."""
    return _CURRENT.get()


@contextmanager
def acting(caller: Caller) -> Iterator[Caller]:
    """Run a call as ``caller``: everything inside reads it (a thread started with ``asyncio.to_thread`` or a
    threadpool copies it)."""
    token = _CURRENT.set(caller)
    try:
        yield caller
    finally:
        _CURRENT.reset(token)


def require(what: str) -> Caller:
    """The caller of the call running now, or :class:`NoCaller`: ``what`` names the work refused."""
    caller = _CURRENT.get()
    if caller is None:
        raise NoCaller(f"{what} was refused: the call names nobody.")
    return caller


def person_of(workspace_path: Path, caller: Caller, what: str) -> str:
    """The person a call acts for when it names none: a person's own (through the admin, a phone or an app), the
    owner for the owner at this machine ("" before setup). The core itself and an app on its own act for nobody: a
    call of theirs that needs a person names one, else :class:`NoCaller`."""
    if caller.person_id:
        return caller.person_id
    if caller.kind == OWNER_BEFORE_SETUP:
        return ""
    if caller.kind == OWNER_HERE:
        from .people import list_people
        from .talkers import owner_person

        owner = owner_person(list_people(workspace_path))
        return owner.person_id if owner else ""
    raise NoCaller(f"{what} needs a person, and {caller.said()} names none.")


# ---------------------------------------------------------------------------
# The one rights check
# ---------------------------------------------------------------------------


def reach(caller: Caller, workspace_path: Path, feature: str, action: str) -> Reach:
    """How far ``caller`` reaches for a core right (``feature``, ``action``; :data:`OWNER_ONLY` for the owner's):
    "all", "own" (a grant for their own things) or "no". A feature the owner switched off grants nothing to anyone,
    the owner included; an app on its own holds no person's right (its approvals are app_asks.py's)."""
    if feature:
        from ..runtime.preferences_runtime import switched_off

        if switched_off(workspace_path, feature):
            return "no"
    if caller.owner_grade:
        return "all"
    if (feature, action) == OWNER_ONLY or caller.kind == APP:
        return "no"
    from .core_features import CORE_BY_ID

    return sdk_reach(caller.roles, feature, action, CORE_BY_ID)


def allowed(caller: Caller, workspace_path: Path, feature: str, action: str) -> bool:
    """Whether ``caller`` may use this right at all (for their own things at least)."""
    return reach(caller, workspace_path, feature, action) != "no"


def chat_user_of(workspace_path: Path, what: str) -> tuple[int, str, bool]:
    """The chat user a call outside Hiro's turn acts for (the admin, the hiro command): whose reminders, memory and
    conversations it reads and changes. Returns (chat user, their name, owner-grade). The owner at this machine and the
    owner before setup act for the owner (the seeded chat user); a person through the admin for themself; the core
    itself and an app on their own for nobody: :class:`NoCaller`."""
    caller = require(what)
    if caller.kind in (OWNER_HERE, OWNER_BEFORE_SETUP):
        from .data_store import get_default_user_id

        return get_default_user_id(workspace_path), "the owner", True
    if not caller.person_id:
        raise NoCaller(f"{what} needs a person, and {caller.said()} names none.")
    from .people import get_person, list_people
    from .talkers import chat_user_for

    person = get_person(workspace_path, caller.person_id)
    user_id = chat_user_for(workspace_path, person, list_people(workspace_path)) if person is not None else None
    if user_id is None:
        raise NoCaller(f"{what} was refused: {caller.said()} isn't in the family list.")
    return user_id, caller.name or "this person", caller.owner_grade
