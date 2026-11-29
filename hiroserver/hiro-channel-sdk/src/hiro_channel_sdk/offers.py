"""What an extension offers, typed, and one form for a link to a page (the unified communication plan's phase 3).

An extension's description (``ExtensionInfo.offers``) holds four slots, each a list of typed entries, one type per
row: the core reads them by their type and refuses a description whose entry fits none (at sign-in, naming it), so it
can list and check what every extension offers without knowing the extension. A new kind of entry joins a slot as a
new type with its own fields.

=========  ============================================================  =====================================
Slot       Entry                                                         Fields
=========  ============================================================  =====================================
knows      A method other extensions may ask (a question)                method, name, says
can_do     A method other extensions may ask (an action)                 method, name, says
tells      Something it sends ``resource.changed`` for                   resource, name, says
shows      Its site: the app switcher, the Apps card, the one sign-in   kind "site", title, icon, url, roles
=========  ============================================================  =====================================

A link to a page is ``PageLink``: the app's name (``home``) or none for the core's admin, and the page with its query.
It holds no sign-in: the one sign-in already lands a signed-out person on the page. The core turns it into an address
when it shows it (hirocli ``runtime/page_links.py``).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator


class _Entry(BaseModel):
    # An entry with a field its type doesn't have is refused: it is a mistake, or a type the core doesn't know yet.
    model_config = ConfigDict(extra="forbid")


class MethodEntry(_Entry):
    """A method other extensions may ask, through the core (``extensions.ask``); answered with ``register_request``."""

    method: str = Field(min_length=1)
    name: str = Field(min_length=1)
    says: str = ""


class TellsEntry(_Entry):
    """Something the extension says changed with ``resource.changed {resource, ids?}``: a hint, never the data. The
    core drops a ``resource.changed`` for a resource no entry names, with a warning."""

    resource: str = Field(min_length=1)
    name: str = Field(min_length=1)
    says: str = ""


class SiteEntry(_Entry):
    """The extension's site (constants: ``OFFER_KIND_SITE``): its card in the app switcher and the Apps card, and
    where the one sign-in sends a person back. ``roles`` [] = every role."""

    kind: Literal["site"]
    title: str = Field(min_length=1)
    icon: str = ""
    url: str = Field(min_length=1)
    roles: list[str] = Field(default_factory=list)


class ExtensionOffers(BaseModel):
    """What the extension offers: four slots of typed entries."""

    knows: list[MethodEntry] = Field(default_factory=list)  # questions it answers
    can_do: list[MethodEntry] = Field(default_factory=list)  # actions it takes (no app offers a sign-in: the core's)
    tells: list[TellsEntry] = Field(default_factory=list)  # what it says changed
    shows: list[SiteEntry] = Field(default_factory=list)  # its site


class PageLink(BaseModel):
    """A link to one page: an app's (``app``, its name: ``home``) or the core admin's (``app`` None), and the page with
    its query (``/streams?cam=cam3``)."""

    model_config = ConfigDict(extra="forbid")

    app: str | None = None
    path: str

    @field_validator("path")
    @classmethod
    def _a_page_on_the_site(cls, path: str) -> str:
        # Only a page on that site: never another site ("//evil.example", "https://...").
        if not path.startswith("/") or path.startswith(("//", "/\\")):
            raise ValueError("a page's path starts with one / (/streams?cam=cam3)")
        return path


# --- setup: one item shape for the core and every app (Onboarding, phase 3) ---------------------------------------
#
# An item is one thing to set before (needed) or after (optional) the core or an app is of use: the core's own items
# (its setup tools) and each app's (``extension.setup``) have this one shape, so the admin and ``hiro setup`` draw them
# all the same way. ``done`` is read from what is stored, never by calling out; a value is saved only after its check
# passes (``extension.setup_save``), and a secret's value is never sent back.

SETUP_NEEDED = "needed"  # nothing opens (the wizard, an app's setup sheet) until it is done
SETUP_OPTIONAL = "optional"
SETUP_LEVELS = (SETUP_NEEDED, SETUP_OPTIONAL)

# The kinds of value a field takes: the admin and the terminal draw each its own way.
FIELD_TEXT = "text"
FIELD_ADDRESS = "address"  # an http(s):// or ws(s):// address
FIELD_SECRET = "secret"  # a key or a token: typed hidden, never sent back, never printed
FIELD_CHOICE = "choice"  # one of its options
FIELD_FOLDER = "folder"  # a folder on the core's machine
FIELD_AI = "ai"  # an AI pick: one of its options, the AI profiles or models it may use
FIELD_KINDS = (FIELD_TEXT, FIELD_ADDRESS, FIELD_SECRET, FIELD_CHOICE, FIELD_FOLDER, FIELD_AI)
PICKED_KINDS = (FIELD_CHOICE, FIELD_AI)  # the kinds whose value is one of their options


class SetupChoice(BaseModel):
    """One option of a choice or an AI pick: the value saved and what it is in words."""

    model_config = ConfigDict(extra="forbid")

    value: str
    label: str


class SetupField(BaseModel):
    """One value an item takes: its key, what it is in words, its kind, whether it must be given, its value now (never a
    secret's: ``None``), and a choice's options."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1)
    label: str = Field(min_length=1)
    kind: Literal["text", "address", "secret", "choice", "folder", "ai"] = FIELD_TEXT
    required: bool = True
    value: str | None = None
    options: list[SetupChoice] = Field(default_factory=list)

    @field_validator("value")
    @classmethod
    def _never_a_secret(cls, value: str | None, info: ValidationInfo) -> str | None:
        # A secret's value never leaves its owner: refused here, so neither the core nor an app can send one by mistake.
        if value is not None and info.data.get("kind") == FIELD_SECRET:
            raise ValueError("a secret's value is never sent")
        return value


class SetupNext(BaseModel):
    """What to try once an item is done ("Say hi to Hiro"), and the page where."""

    model_config = ConfigDict(extra="forbid")

    words: str = Field(min_length=1)
    link: PageLink


class SetupItem(BaseModel):
    """One thing to set in the core or an app (``extension.setup``, the core's setup tools): its id in its owner, what it
    is in words, needed or optional, the group it is part of in words ("Get Hiro talking"), whether it is done, the
    values it takes (none: it is set on its page), the page that sets it in full, and what to try once it is done."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    level: Literal["needed", "optional"] = SETUP_NEEDED
    group: str = ""
    done: bool
    fields: list[SetupField] = Field(default_factory=list)
    link: PageLink
    next: SetupNext | None = None


class SetupSaved(BaseModel):
    """``extension.setup_save``'s answer: saved (``done`` says whether the item is now done), or the field at fault and
    what to fix in words, and nothing saved. Never holds a value."""

    model_config = ConfigDict(extra="forbid")

    saved: bool
    done: bool = False
    field: str = ""
    fix: str = ""


def refused(field: str, fix: str) -> SetupSaved:
    """A value at fault: nothing is saved."""
    return SetupSaved(saved=False, field=field, fix=fix)


def check_values(fields: list[SetupField], values: dict[str, str]) -> SetupSaved | None:
    """The rules every item's values follow, before the owner's own check: no key the item doesn't take, every required
    value given, a choice one of its options, an address an address. None when they hold. Pure: the core runs it for its
    own items and the kit for an app's, so both refuse the same way."""
    by_key = {f.key: f for f in fields}
    for key in values:
        if key not in by_key:
            return refused(key, f"It takes no value named {key!r}.")
    for f in fields:
        value = values.get(f.key, "").strip()
        if not value:
            if f.required:
                return refused(f.key, f"{f.label} is needed.")
            continue
        if f.kind in PICKED_KINDS and value not in {o.value for o in f.options}:
            return refused(f.key, f"Pick one of the options for {f.label}.")
        if f.kind == FIELD_ADDRESS and not value.startswith(("http://", "https://", "ws://", "wss://")):
            return refused(f.key, f"{f.label} starts with http:// (for example http://homeassistant.local).")
    return None
