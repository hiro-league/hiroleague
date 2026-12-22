"""What the app is as a HiroLeague extension: told once, beside which app it is (`hiro_extension_kit.setup(...,
extension=Extension(...))`), and read by the link, sign-in, the family copy and the route check when they run.

Backend kit, step 3: each app's hiroleague.py, auth/access.py and auth/guard.py held these as constants; the code
around them was the same in every app and is the kit's now.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hiro_channel_sdk import ExtensionFeature, ExtensionSearchUse, ExtensionUse, ExtensionVoiceUse
from hiro_channel_sdk.approvals import AppAsk
from hiro_channel_sdk.offers import FIELD_AI, FIELD_KINDS, FIELD_TEXT, SETUP_LEVELS, SETUP_NEEDED
from hiro_channel_sdk.pictures import AppPicture
from hiro_commons.logging_foundation.story import Declared
from hiro_commons.rules import Rule

from .auth.identity import Caller


@dataclass(frozen=True)
class OtherWay:
    """An app's own way in beside HiroLeague's sign-in (HomeHiro: HA's add-on, whose headers name an HA user).

    `caller(headers)`: who the headers name (a Caller whose `way` says which way, `other_id` who it names there), or
    None. `person_of(session, other_id)`: the core person they are (the app's links), or "": they wait, and
    `not_linked(name)` says why. `elsewhere`: the words the sign-in page's failure adds before "ask the owner"."""

    caller: Callable[[Mapping[str, str]], Caller | None]
    person_of: Callable[[Any, str], str]
    not_linked: Callable[[str], str]
    elsewhere: str = ""


@dataclass(frozen=True)
class UsersScope:
    """What an app keeps per user beside their role (HomeHiro's My room: the linked person, and the rooms and things
    picked), shown and set on Settings → Users (the UI kit's `UsersScope`).

    `read(session, user)`: the user's extra fields (`person`, `person_things`, `areas`, `things`). `check(session,
    user, areas, things)`: raises Invalid for a pick the user can't have. `write(session, user, areas, things)`: keeps
    them (the caller commits)."""

    read: Callable[[Any, Any], dict[str, Any]]
    check: Callable[[Any, Any, list[str], list[str]], None]
    write: Callable[[Any, Any, list[str], list[str]], None]


@dataclass(frozen=True)
class SetupInput:
    """One value a setup step takes (the SDK's `SetupField` without its value now): its key, what it is in words, its
    kind (offers.FIELD_KINDS: text, address, secret, choice, folder, ai), whether it must be given, and a choice's or an
    AI pick's options, as (value, words) pairs or a function that lists them when asked; `placeholder` and `hint` say
    how it is asked. `use`: an AI pick of one of the app's declared uses (`Extension.uses`): the core lists the profiles
    that can serve it and keeps the pick itself (its ai.uses), so the app gives no options and never takes the value."""

    key: str
    label: str
    kind: str = FIELD_TEXT
    required: bool = True
    options: Sequence[tuple[str, str]] | Callable[[], Sequence[tuple[str, str]]] = ()
    placeholder: str = ""
    hint: str = ""
    use: str = ""


class SetupProblem(Exception):
    """A step's check found a value at fault (`SetupStep.check`): the field's key and what to fix, in words for the
    owner. Nothing is saved."""

    def __init__(self, field: str, fix: str) -> None:
        super().__init__(fix)
        self.field = field
        self.fix = fix


@dataclass(frozen=True)
class SetupStep:
    """One thing the owner sets in the app (`Extension.setup`), which the core shows in its admin and `hiro setup`
    (`extension.setup`) and fills (`extension.setup_save`).

    `id`, `title`: the step and what it is in words. `path`: the app's page that sets it in full (`/settings`).
    `done()`: whether what it needs is stored, read from the app's own store (never a call to its system). `level`:
    needed or optional (offers.SETUP_LEVELS). `group`: what the owner gets from it, in words ("Reach Home Assistant").

    `fields`: the values it takes, so the core can draw it; none: it is set on its page only. `values()`: their values
    now, by key (a secret's is never read out: the kit drops it). `check(values)`: raises `SetupProblem` for a value at
    fault, and may read the app's system (Home Assistant answers its token). `save(values)`: keeps them, called only
    after every check passed. `next_words`, `next_path`: what to try once it is done ("Open your rooms", "/rooms").

    Every function runs in a worker thread: it may read the database or the app's system."""

    id: str
    title: str
    path: str
    done: Callable[[], bool]
    level: str = SETUP_NEEDED
    group: str = ""
    fields: Sequence[SetupInput] = ()
    values: Callable[[], Mapping[str, str]] | None = None
    check: Callable[[dict[str, str]], None] | None = None
    save: Callable[[dict[str, str]], None] | None = None
    next_words: str = ""
    next_path: str = ""

    def __post_init__(self) -> None:
        # A declaration's mistakes, caught when the app starts (and in its contract's test), not when the owner saves.
        if self.level not in SETUP_LEVELS:
            raise ValueError(f"setup step {self.id!r}: level is one of {SETUP_LEVELS}, not {self.level!r}")
        for f in self.fields:
            if f.kind not in FIELD_KINDS:
                raise ValueError(f"setup step {self.id!r}: field {f.key!r} is one of {FIELD_KINDS}, not {f.kind!r}")
            if f.use and f.kind != FIELD_AI:
                raise ValueError(f"setup step {self.id!r}: field {f.key!r} names a use, so it is an AI pick (kind ai)")
        if any(not f.use for f in self.fields) and self.save is None:
            # An AI pick of a use is kept by the core: a step of those alone has nothing of its own to save.
            raise ValueError(f"setup step {self.id!r} takes values but has no save")
        if bool(self.next_words) != bool(self.next_path):
            raise ValueError(f"setup step {self.id!r}: its next step needs both its words and its page")


def ask(permission: str, why: str, *, required: bool = True, to: str | None = None,
        methods: Sequence[str] = ()) -> AppAsk:
    """One thing the app asks to do on its own (`Extension.asks`): a permission of the SDK's (approvals.py:
    `PEOPLE_SEE`, `PEOPLE_NOTIFY`, `APPS_ASK`...), why in one line for the owner, and whether the app can't work
    without it (`required`: declining it declines the app). An ask of another app names it (`to`) and each method it
    asks of it (`methods`, each one the other app offers): the owner approves each method on its own
    (`ask(APPS_ASK, why, to="net", methods=["net.usage", "net.summary"])`)."""
    return AppAsk(permission=permission, why=why, required=required, to=to, methods=list(methods))


@dataclass(frozen=True)
class Extension:
    name: str  # its name in the core ("net"): the core's sign-in page is asked `?for=net`, other apps ask `net.*`
    version: str  # the app's version, declared to the core
    description: str  # one line, shown in the core's admin
    repo: str  # its repo ("nethiro"): CodeHiro keeps a report for it (the core's extensions.list)
    port: int  # where it listens on the core's machine (its Dockerfile's uvicorn port): sent with a name claim
    site_title: str  # its name in the app grid and on its Apps card in the core ("NetHiro")
    site_icon: str  # the icon drawn for it where it has no picture ("network")
    features: Sequence[ExtensionFeature]  # what a role may do in it, granted per role in the core
    # Its own picture, the large image the grid of apps shows: a PNG or WebP file in the app's package, so it ships with
    # the build as its name and description do. None: the grid draws site_icon, large. (The small icon beside the app's
    # name is its frontend's: lib/app/app-icon.webp.)
    picture: Path | None = None
    # Every route's rule (hiro_commons.rules, checked by auth/guard.py), first match wins.
    rules: Sequence[Rule] = ()
    knows: Sequence[dict[str, Any]] = ()  # the questions other apps may ask it (offers.knows)
    can_do: Sequence[dict[str, Any]] = ()  # what other apps may ask it to do, and sign-ins it offers (offers.can_do)
    # What it says changed (offers.tells): {"resource", "name", "says"}, each sent with hiroleague.tell_changed()
    tells: Sequence[dict[str, Any]] = ()
    uses: Sequence[ExtensionUse] = ()  # what it asks the core's AI for
    # Every ask kept in its LLM requests log (llm/recorder.py: a table in the app's database, Logs → LLM requests).
    # False: not kept (CodeHiro, which has no such page and keeps its own store); the core counts each ask all the
    # same, under its label (its Logs → AI usage).
    llm_log: bool = True
    voice_uses: Sequence[ExtensionVoiceUse] = ()  # what it asks the core to say aloud
    embed_uses: Sequence[ExtensionSearchUse] = ()  # what it asks the core to turn into vectors (llm.search.embed)
    rerank_uses: Sequence[ExtensionSearchUse] = ()  # what it asks the core to put in order (llm.search.rerank)
    # Its address until a name is claimed, e.g. HomeHiro's hand-written http://homehiro.local. "": none, and the app
    # claims <name>.hiro.local by itself on its first connection.
    site_default: str = ""
    # The roles its Apps card and app-switcher tile are shown to (offers.shows' `roles`); () = every role. CodeHiro:
    # the owner only, since it refuses everyone else at sign-in.
    site_roles: Sequence[str] = ()
    other_way: OtherWay | None = None  # another way in beside HiroLeague's sign-in (HomeHiro: HA's add-on)
    users_scope: UsersScope | None = None  # what the app keeps per user beside their role (HomeHiro: My room)
    # Each time the family copy is written (family.py), before the users' roles are worked out again: the app tidies its
    # own rows that name core people, `fn(session, core_person_ids, now)`, and says what it changed (HomeHiro: its
    # people's links to someone gone from the list)
    family_tidy: Callable[[Any, set[str], Any], list[str]] | None = None
    auth: bool = True  # False: sign-in off (AUTH=off, a dev copy), everyone is the owner
    # The outside systems its work reaches, by the switchboard's names (hiro_commons.switchboard.SYSTEMS: "ha",
    # "frigate", "ai"...): the ones it reaches itself, each behind `switchboard.gate` in its client (the contract's
    # test), and the ones it reaches through the core. The banner on a test environment's pages says their modes.
    systems: Sequence[str] = ()
    # The stories its features start and name (the logging plan's phase 6a): each with its kind (conversation, event,
    # round, action, job) and what people call it. The code names one with `story.named("<name>", title=...)` or a
    # round's `story_name=`; the contract's test checks the two agree. The core's admin lists them by these.
    stories: Sequence[Declared] = ()
    outputs: bool = True  # False: nothing is sent or spoken (OUTPUTS=off, a dev copy): whatsapp.py logs it instead
    # Where each role's rights were copied from once, when this app took a feature over from another (Phase 9b, 9c:
    # "home"), and that feature's name for the log line ("System health"). None: nothing to copy.
    rights_from: str | None = None
    rights_from_what: str = ""
    # Permissions phase 6: the areas that group several of its features ({area id: name}), shown on the core's Roles
    # page; and the permissions it renamed ({old key: [new keys]}), moved once in each role by the core (family.py).
    areas: Mapping[str, str] = field(default_factory=dict)
    renamed_rights: Mapping[str, Sequence[str]] = field(default_factory=dict)
    # Permissions phase 8: what it asks to do on its own (an automation at night, an alert), each with why, written
    # with `ask(...)`; the owner approves them at pairing. The kit adds ai.use, voice.speak and ai.search for the uses
    # it declares (hiroleague.py `info_for`). None: not updated yet, so the core changes nothing for it; () asks
    # nothing beyond those.
    asks: Sequence[AppAsk] | None = None
    # Installing apps, phase 5; Onboarding, phase 3: what the owner sets once it is installed (its HA address, a token),
    # each with whether it is done, the values it takes and their check; the core asks (`extension.setup`) and fills
    # (`extension.setup_save`). () = nothing.
    setup: Sequence[SetupStep] = ()
    by_id: dict[str, ExtensionFeature] = field(init=False, repr=False)
    image: AppPicture | None = field(init=False, repr=False)  # `picture`, read once

    def __post_init__(self) -> None:
        # Read here, so a missing or wrong file stops the build and the tests, not the grid later
        object.__setattr__(self, "image", AppPicture.read(self.picture) if self.picture else None)
        object.__setattr__(self, "by_id", {f.id: f for f in self.features})


_extension: Extension | None = None


def setup(extension: Extension) -> None:
    global _extension
    _extension = extension


def ext() -> Extension:
    """What this app declares as an extension."""
    if _extension is None:
        raise RuntimeError("hiro_extension_kit isn't set up as an extension: the app's package passes "
                           "extension=Extension(...) to hiro_extension_kit.setup(...)")
    return _extension
