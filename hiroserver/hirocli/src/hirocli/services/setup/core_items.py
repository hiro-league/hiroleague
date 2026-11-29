"""The core's own setup items (Onboarding, phase 3): what one person sets before Hiro is of use (needed) and after
(optional), in the one item shape every app answers too (the SDK's ``SetupItem``).

=========  ========  ===================================================================  ======================
Item       Level     Done when (read from what is stored, never a call out)               Filled by
=========  ========  ===================================================================  ======================
owner      needed    someone holds the Owner role and has an admin sign-in                its fields: name, sign-in, password
ai         needed    Hiro's chat profile is picked, and memory's embedding profile too     its fields: provider, key, memory
                     (or memory was left for later: off)
memory     optional  memory is on and its embedding profile is picked                      its page
family     optional  the family list holds someone beside the owner                         its page
phone      optional  a device is paired                                                    its page
whatsapp   optional  the WhatsApp channel is set up and on                                 its page
voice      optional  Hiro's voice profile is picked (spoken replies)                        its page
name       optional  always: the core has a name (``hiro`` as shipped)                      its page
=========  ========  ===================================================================  ======================

A value is saved only after its check passes: the SDK's rules (``offers.check_values``), then the item's own (an AI key
is checked with its provider's model list, ``key_check``). A secret is never read back. The owner's one name is also
what Hiro calls them and the name their memory is kept under (``memory.user_name``), written once.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from hiro_channel_sdk.offers import (FIELD_CHOICE, FIELD_SECRET, SETUP_NEEDED, SETUP_OPTIONAL, PageLink,
                                     SetupChoice, SetupField, SetupItem, SetupNext, SetupSaved, check_values, refused)
from hiro_commons.log import Logger

from ...domain.channel_config import load_channel_config
from ...domain.config import load_config
from ...domain.credential_store import CredentialStore
from ...domain.model_catalog import get_model_catalog
from ...domain.onboarding_defaults import apply_onboarding_defaults_to_preferences
from ...domain.pairing import load_approved_devices
from ...domain.people import OWNER_ROLE, PeopleError, list_people
from ...domain.preferences import EmbeddingProfile, WorkspacePreferences, load_preferences, save_preferences
from ...domain.preferences.jobs import unique_profile_id
from ...domain.preferences.resolvers import resolve_graphiti_embedder_model
from .key_check import CHECKS, check_key

log = Logger.get("SETUP")

CORE = None  # an item's link to the core's own admin (PageLink.app None)
MEMORY_LATER = "later"  # the AI item's memory choice: memory off for now, an optional item left
WHATSAPP = "whatsapp"
GROUP_YOU = "You"
GROUP_TALKING = "Get Hiro talking"
GROUP_FAMILY = "Your family"
GROUP_REACH = "Reach Hiro"
GROUP_HEAR = "Hear Hiro"
GROUP_NAME = "Your Hiro"
SAY_HI = SetupNext(words="Say hi to Hiro", link=PageLink(app=CORE, path="/chats"))


class SetupError(ValueError):
    """A fill the core can't take: no item with that id, or an item set on its page. Its message is for people."""


@dataclass(frozen=True)
class Context:
    """The workspace an item is read and saved in."""

    workspace_id: str
    path: Path


@dataclass(frozen=True)
class CoreItem:
    """One of the core's items: how it reads (`read`) and, when it takes values, how it saves them (`save`, called
    after the SDK's rules passed; it runs the item's own check first and answers a refusal, or saves)."""

    id: str
    read: Callable[[Context], SetupItem]
    save: Callable[[Context, dict[str, str]], SetupSaved] | None = None


# --- the owner ---------------------------------------------------------------------------------------------------


def _owner(ctx: Context):  # noqa: ANN202 (a Person or None)
    return next((p for p in list_people(ctx.path) if OWNER_ROLE in p.role_ids and p.sign_in), None)


def _read_owner(ctx: Context) -> SetupItem:
    owner = _owner(ctx)
    return SetupItem(
        id="owner", title="You, the owner", level=SETUP_NEEDED, group=GROUP_YOU, done=owner is not None,
        fields=[SetupField(key="name", label="Your name", value=owner.name if owner else None),
                SetupField(key="sign_in", label="The name you sign in with", value=owner.sign_in if owner else None),
                SetupField(key="password", label="A password (at least 8 characters)", kind=FIELD_SECRET)],
        link=PageLink(app=CORE, path="/people"))


def _save_owner(ctx: Context, values: dict[str, str]) -> SetupSaved:
    # Only while nobody is the owner: afterwards the owner's sign-in changes on People (or `hiro people owner`), and a
    # changed name would split what Hiro remembers of them.
    if (owner := _owner(ctx)) is not None:
        return refused("name", f"{owner.name} is the owner already: change their sign-in on the People page.")
    from ...tools.people import owner_sign_in  # the owner's sign-in, made one way (tools/people.py)

    try:
        owner_sign_in(ctx.path, name=values["name"], sign_in=values["sign_in"], password=values["password"])
    except PeopleError as exc:  # its words name what to fix (a short password, a sign-in name taken)
        words = str(exc)
        field = "password" if "password" in words.lower() else "sign_in" if "sign" in words.lower() else "name"
        return refused(field, words)
    prefs = load_preferences(ctx.path)
    if not prefs.memory.user_name:  # set once: memory keeps everything it learns under this name
        prefs.memory.user_name = values["name"]
        save_preferences(ctx.path, prefs)
    return SetupSaved(saved=True, done=True)


# --- the AI key, with Hiro's chat model and memory's model picked from it ---------------------------------------------


def _key_providers() -> list[SetupChoice]:
    """The providers whose key the item takes: those with a check, as the catalog names them, in its order."""
    catalog = get_model_catalog()
    out = []
    for pid in CHECKS:
        prov = catalog.get_provider(pid)
        if prov is not None and not prov.hidden:
            out.append(SetupChoice(value=pid, label=prov.display_name))
    return out


def _chat_picked(prefs: WorkspacePreferences) -> bool:
    return bool(prefs.llm.chat_profile) and prefs.llm.chat_profile in prefs.ai.profiles


def _memory_ready(prefs: WorkspacePreferences) -> bool:
    return prefs.memory.enabled and resolve_graphiti_embedder_model(prefs) is not None


def _read_ai(ctx: Context) -> SetupItem:
    prefs = load_preferences(ctx.path)
    chat = prefs.ai.profiles.get(prefs.llm.chat_profile or "")
    provider = chat.model.split(":", 1)[0] if chat is not None and ":" in chat.model else None
    done = _chat_picked(prefs) and (_memory_ready(prefs) or not prefs.memory.enabled)
    return SetupItem(
        id="ai", title="An AI key", level=SETUP_NEEDED, group=GROUP_TALKING, done=done,
        fields=[SetupField(key="provider", label="Its provider", kind=FIELD_CHOICE, options=_key_providers(),
                           value=provider if provider in CHECKS else None),
                SetupField(key="api_key", label="The key", kind=FIELD_SECRET),
                SetupField(key="memory", label="Memory, when the provider has no model for it", kind=FIELD_CHOICE,
                           required=False, options=[SetupChoice(value=MEMORY_LATER, label="Later: memory off for now")])],
        link=PageLink(app=CORE, path="/catalog"), next=SAY_HI)


def _memory_model(provider_id: str) -> str | None:
    """The provider's own embedding model for memory (the catalog's recommendation), or None: it has none."""
    return get_model_catalog().suggested_defaults(provider_id).get("embedding")


def _save_ai(ctx: Context, values: dict[str, str]) -> SetupSaved:
    pid, key, later = values["provider"], values["api_key"], values.get("memory") == MEMORY_LATER
    prov = get_model_catalog().get_provider(pid)
    name = prov.display_name if prov is not None else pid
    prefs = load_preferences(ctx.path)
    embedder = _memory_model(pid)
    needs_memory = prefs.memory.enabled and resolve_graphiti_embedder_model(prefs) is None
    # Decided before anything is saved: a key that would leave memory with no model asks the person once.
    if needs_memory and embedder is None and not later:
        return refused("memory", f"{name} has no model for memory. Pick later to leave memory off for now, or "
                                 "fill this again with an OpenAI or Google key, whose memory model is picked too.")
    if (fix := check_key(pid, name, key)) is not None:
        return refused("api_key", fix)
    CredentialStore(ctx.path, ctx.workspace_id).set_api_key(pid, key)
    picked = apply_onboarding_defaults_to_preferences(ctx.path, ctx.workspace_id, [pid])  # chat, listening
    prefs = load_preferences(ctx.path)
    memory = ""
    if needs_memory and embedder is not None:
        profile_id = unique_profile_id(prefs.embedding.profiles, "memory")
        prefs.embedding.profiles[profile_id] = EmbeddingProfile(label="Memory", model=embedder)
        prefs.graph.embedder_profile = profile_id
        memory = embedder
    elif needs_memory and later:
        prefs.memory.enabled = False  # said on the item: memory is an optional item now
    save_preferences(ctx.path, prefs)
    log.info(f"✅ AI key added — {name} · {', '.join(s.catalog_kind for s in picked) or 'nothing'} picked"
             f"{f', memory on {memory}' if memory else ', memory later' if later and needs_memory else ''}",
             provider=pid)
    return SetupSaved(saved=True, done=_read_ai(ctx).done)


# --- the optional items, each set on its page -------------------------------------------------------------------


def _on_a_page(item_id: str, title: str, group: str, path: str, done: Callable[[Context], bool]) -> CoreItem:
    def read(ctx: Context) -> SetupItem:
        return SetupItem(id=item_id, title=title, level=SETUP_OPTIONAL, group=group, done=done(ctx),
                         link=PageLink(app=CORE, path=path))

    return CoreItem(item_id, read)


def _whatsapp_on(ctx: Context) -> bool:
    cfg = load_channel_config(ctx.path, WHATSAPP)
    return cfg is not None and cfg.enabled


def _read_name(ctx: Context) -> SetupItem:
    name = load_config(ctx.path).core_name
    return SetupItem(id="name", title=f"The core's name: {name}", level=SETUP_OPTIONAL, group=GROUP_NAME, done=True,
                     link=PageLink(app=CORE, path="/server"))


ITEMS: tuple[CoreItem, ...] = (
    CoreItem("owner", _read_owner, _save_owner),
    CoreItem("ai", _read_ai, _save_ai),
    _on_a_page("memory", "Memory", GROUP_TALKING, "/catalog?tab=uses",
               lambda ctx: _memory_ready(load_preferences(ctx.path))),
    _on_a_page("family", "Your family", GROUP_FAMILY, "/people", lambda ctx: len(list_people(ctx.path)) > 1),
    _on_a_page("phone", "The phone app", GROUP_REACH, "/devices", lambda ctx: bool(load_approved_devices(ctx.path))),
    _on_a_page("whatsapp", "WhatsApp", GROUP_REACH, "/extensions", _whatsapp_on),
    _on_a_page("voice", "Spoken replies", GROUP_HEAR, "/catalog?tab=voices",
               lambda ctx: load_preferences(ctx.path).voice.hiro_profile is not None),
    CoreItem("name", _read_name),
)
_BY_ID = {item.id: item for item in ITEMS}


def read_items(ctx: Context) -> list[SetupItem]:
    """Every item of the core, read now from what is stored."""
    return [item.read(ctx) for item in ITEMS]


def fill(ctx: Context, item_id: str, values: dict[str, str]) -> tuple[SetupItem, SetupSaved]:
    """Fill one of the core's items: the SDK's rules, then the item's own check, then its save. Answers the item as it
    was read and the outcome; refuses an unknown item or one set on its page (`SetupError`)."""
    item = _BY_ID.get(item_id)
    if item is None:
        raise SetupError(f"The core has no setup item {item_id!r}.")
    read = item.read(ctx)
    if item.save is None or not read.fields:
        raise SetupError(f"{read.title} is set on its page in the admin ({read.link.path}).")
    values = {k: v.strip() for k, v in values.items()}
    if (wrong := check_values(read.fields, values)) is not None:
        outcome = wrong
    else:
        outcome = item.save(ctx, values)
    if not outcome.saved:
        # The field and what to fix, never the value.
        log.info(f"⚠️ Setup not saved — {read.title} · {outcome.field}", fix=outcome.fix)
    return read, outcome
