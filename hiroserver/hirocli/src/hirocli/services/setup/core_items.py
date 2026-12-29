"""The core's own setup items (Onboarding, phase 3): what one person sets before Hiro is of use (needed) and after
(optional), in the one item shape every app answers too (the SDK's ``SetupItem``).

=========  ========  ===================================================================  ======================
Item       Level     Done when (read from what is stored, never a call out)               Filled by
=========  ========  ===================================================================  ======================
owner      needed    someone holds the Owner role and has an admin sign-in                its fields: name, sign-in, password
ai         needed    Hiro's chat profile is picked                                         its fields: provider, key, and
                                                                                          the models for chat, listening
                                                                                          and memory (shown, recommended
                                                                                          one marked, changeable), and
                                                                                          a voice (none unless picked)
memory     optional  memory is on and its embedding profile is picked (long-term memory)  its page
family     optional  the family list holds someone beside the owner                         its page
phone      optional  a device is paired                                                    its page
whatsapp   optional  the WhatsApp channel is set up and on                                 its page
voice      optional  Hiro's voice profile is picked (spoken replies)                        its page
name       optional  always: the core has a name (``hiro`` as shipped)                      its page
=========  ========  ===================================================================  ======================

A value is saved only after its check passes: the SDK's rules (``offers.check_values``), then the item's own (an AI key
is checked with its provider's model list, ``key_check``). A secret is never read back. The owner's one name is also
what Hiro calls them and the name their memory is kept under (``memory.user_name``), written once.

**Setup is finished with a chat model alone** (Hiro Row 1 - Mind B, Michel, Dec 10). With no model for memory, memory
stays on: what Hiro knows about a person, what is on their mind and the skills need no memory model, and only
long-term memory (the graph, which needs one to search) is left off until one is picked.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from hiro_channel_sdk.offers import (FIELD_AI, FIELD_CHOICE, FIELD_SECRET, SETUP_NEEDED, SETUP_OPTIONAL, PageLink,
                                     SetupChoice, SetupField, SetupItem, SetupNext, SetupSaved, check_values,
                                     recommended, refused)
from hiro_commons.log import Logger

from ...domain.available_models import AvailableModelsService
from ...domain.channel_config import load_channel_config
from ...domain.config import load_config
from ...domain.credential_store import CredentialStore
from ...domain.model_catalog import get_model_catalog
from ...domain.onboarding_defaults import (VoiceChoice, pick_listen_model, pick_voice, picked_voice,
                                           recommended_job_models, voice_choices)
from ...domain.service_keys import KeyNotKept
from ...domain.pairing import load_approved_devices
from ...domain.people import OWNER_ROLE, PeopleError, list_people
from ...domain.preferences import EmbeddingProfile, WorkspacePreferences, load_preferences, picked_listen_profile
from ...domain.preferences.jobs import preset_profile, set_background_profiles, unique_profile_id
from ...domain.preferences.resolvers import resolve_graphiti_embedder_model
from ...runtime.preferences_runtime import preferences_runtime_for
from .key_check import check_key

log = Logger.get("SETUP")

CORE = None  # an item's link to the core's own admin (PageLink.app None)
CHAT, LISTEN, MEMORY = "chat_model", "listen_model", "memory_model"  # the AI item's model fields
VOICE = "voice"  # the AI item's voice field
VOICE_OFF = "off"  # its choice for no voice for now, the one taken when none is picked
# The providers whose key the AI item takes: each recommends a chat model in the catalog
KEY_PROVIDERS = ("openai", "anthropic", "google", "deepseek")
MEMORY_LATER = "later"  # the AI item's memory choice: no memory model for now, long-term memory left as an optional item
WHATSAPP = "whatsapp"
GROUP_YOU = "You"
GROUP_TALKING = "Get Hiro talking"
GROUP_FAMILY = "Your family"
GROUP_REACH = "Reach Hiro"
GROUP_HEAR = "Hear Hiro"
GROUP_NAME = "Your server"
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
        id="owner", title="About you", level=SETUP_NEEDED, group=GROUP_YOU, done=owner is not None,
        fields=[SetupField(key="name", label="What Hiro calls you", placeholder="Your first name or a nickname",
                           value=owner.name if owner else None),
                SetupField(key="sign_in", label="Sign-in name", value=owner.sign_in if owner else None),
                SetupField(key="password", label="Password", kind=FIELD_SECRET, confirm=True,
                           placeholder="At least 8 characters", hint="You sign in to HiroLeague with it.")],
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
    # Through the preferences' one writer (the running core's copy, under its lock): a save made meanwhile is kept.
    preferences_runtime_for(ctx.path).change(lambda prefs: _name_memory(prefs, values["name"]))
    return SetupSaved(saved=True, done=True)


def _name_memory(prefs: WorkspacePreferences, name: str) -> None:
    if not prefs.memory.user_name:  # set once: memory keeps everything it learns under this name
        prefs.memory.user_name = name


# --- the AI key, with Hiro's chat model and memory's model picked from it ---------------------------------------------


def _key_providers() -> list[SetupChoice]:
    """The providers whose key the item takes: ``KEY_PROVIDERS``, as the catalog names them, in its order."""
    catalog = get_model_catalog()
    out = []
    for pid in KEY_PROVIDERS:
        prov = catalog.get_provider(pid)
        if prov is not None and not prov.hidden:
            out.append(SetupChoice(value=pid, label=prov.display_name))
    return out


def _chat_picked(prefs: WorkspacePreferences) -> bool:
    return bool(prefs.llm.chat_profile) and prefs.llm.chat_profile in prefs.ai.profiles


def _memory_ready(prefs: WorkspacePreferences) -> bool:
    return prefs.memory.enabled and resolve_graphiti_embedder_model(prefs) is not None


def _voice_ready(ctx: Context) -> bool:
    """Hiro speaks: a voice is picked for its replies, and the key of its provider (Google's) is set. A picked voice
    alone isn't: with no key, no reply is ever spoken."""
    voice = load_preferences(ctx.path).voice
    profile = voice.profiles.get(voice.hiro_profile or "")
    return profile is not None and CredentialStore(ctx.path, ctx.workspace_id).is_configured(profile.model.partition(":")[0])


def _models(kind: str) -> list[SetupChoice]:
    """Each key provider's models for `kind` (chat, stt, embedding), as the catalog lists them with none deprecated, each
    going with its provider and the catalog's recommended one first and marked: the person sees what is picked for
    them, and may pick another."""
    catalog = get_model_catalog()
    out: list[SetupChoice] = []
    for pid in KEY_PROVIDERS:
        best = catalog.suggested_defaults(pid).get(kind)
        specs = [m for m in catalog.list_models(provider_id=pid, model_kind=kind) if not m.deprecated_since]
        specs.sort(key=lambda m: m.id != best)  # stable: the recommended one first, the rest in the catalog's order
        out += [SetupChoice(value=m.id, label=m.display_name, when=pid, recommended=m.id == best) for m in specs]
    return out


def _memory_options() -> list[SetupChoice]:
    """Memory's models, and for each provider "not now": recommended where the provider has no model for memory."""
    models = _models("embedding")
    has_one = {o.when for o in models if o.recommended}
    later = [SetupChoice(value=MEMORY_LATER, label="Not now (long-term memory stays off)", when=pid,
                         recommended=pid not in has_one) for pid in KEY_PROVIDERS]
    return models + later


def _voice_options() -> list[SetupChoice]:
    """For each provider that can speak: no voice for now, then its voices."""
    voices = voice_choices(get_model_catalog(), list(KEY_PROVIDERS))
    return [option for pid in dict.fromkeys(v.provider_id for v in voices)
            for option in (SetupChoice(value=VOICE_OFF, label="Off", when=pid, recommended=True),
                           *(SetupChoice(value=v.value, label=v.label, when=pid) for v in voices
                             if v.provider_id == pid))]


def _read_ai(ctx: Context) -> SetupItem:
    prefs = load_preferences(ctx.path)
    chat = prefs.ai.profiles.get(prefs.llm.chat_profile or "")
    listen = picked_listen_profile(prefs)
    provider = chat.model.split(":", 1)[0] if chat is not None and ":" in chat.model else None
    # Done with a chat model alone: a missing memory model only leaves long-term memory off (a fix: the admin stayed
    # locked behind the welcome wizard while memory was on with no memory model)
    done = _chat_picked(prefs)
    fields = [
        SetupField(key="provider", label="Provider", kind=FIELD_CHOICE, options=_key_providers(),
                   value=provider if provider in KEY_PROVIDERS else None),
        SetupField(key="api_key", label="API key", kind=FIELD_SECRET,
                   placeholder="Paste the key from your provider's site"),
        SetupField(key=CHAT, label="Hiro chats with", kind=FIELD_AI, required=False, depends_on="provider",
                   options=_models("chat"), value=chat.model if chat is not None else None),
        SetupField(key=LISTEN, label="Hiro listens with", kind=FIELD_AI, required=False, depends_on="provider",
                   options=_models("stt"), value=listen.model if listen is not None else None,
                   hint="Optional. Hiro understands voice messages. Without it, you type to Hiro."),
    ]
    # Asked while Hiro has no voice: the Voices page changes the one it has
    if picked_voice(prefs) is None:
        fields.append(SetupField(key=VOICE, label="Hiro speaks with", kind=FIELD_CHOICE, required=False,
                                 depends_on="provider", options=_voice_options(),
                                 hint="Optional. Hiro answers in voice too. Without it, Hiro writes."))
    # Memory's model is picked once: another model can't read what memory already keeps, so once memory has one, this
    # item never offers to change it (the Catalog page says what changing it means).
    if resolve_graphiti_embedder_model(prefs) is None:
        fields.append(SetupField(key=MEMORY, label="Hiro remembers with", kind=FIELD_AI, required=False,
                                 depends_on="provider", options=_memory_options(),
                                 hint="Recommended. Hiro searches everything you told it, months back. Without it, "
                                      "Hiro still knows you and what is on your mind."))
    return SetupItem(id="ai", title="AI provider", level=SETUP_NEEDED, group=GROUP_TALKING, done=done, fields=fields,
                     link=PageLink(app=CORE, path="/catalog"), next=SAY_HI)


def _model_name(model_id: str) -> str:
    spec = get_model_catalog().get_model(model_id)
    return spec.display_name if spec is not None else model_id


def _pick_chat(prefs: WorkspacePreferences, model: str, job_models: Mapping[str, str]) -> None:
    """Hiro's chat profile on `model`: the one it has (keeping its tuning), or a new one with the chat preset's; then
    the background jobs' profiles made from it, those in `job_models` on their own model (``set_background_profiles``)."""
    profile = prefs.ai.profiles.get(prefs.llm.chat_profile or "")
    if profile is not None:
        was, profile.model = profile.model, model
        set_background_profiles(prefs, model, chat_was=was, job_models=job_models)
        return
    profile_id = unique_profile_id(prefs.ai.profiles, "hiro-chat")
    prefs.ai.profiles[profile_id] = preset_profile("chat", model)
    prefs.llm.chat_profile = profile_id
    set_background_profiles(prefs, model, job_models=job_models)


def _save_ai(ctx: Context, values: dict[str, str]) -> SetupSaved:
    pid, key = values["provider"], values["api_key"]
    prov = get_model_catalog().get_provider(pid)
    name = prov.display_name if prov is not None else pid
    # A model left empty is the one the item showed as recommended for this provider.
    fields = {f.key: f for f in _read_ai(ctx).fields}
    chat, listen, memory = (values.get(k) or (recommended(fields[k], values) if k in fields else "")
                            for k in (CHAT, LISTEN, MEMORY))
    if not chat:
        return refused(CHAT, f"Hiro's catalog has no chat model of {name}'s yet: pick another provider.")
    if (fix := check_key(pid, name, key)) is not None:
        return refused("api_key", fix)
    try:
        CredentialStore(ctx.path, ctx.workspace_id).set_api_key(pid, key)
    except KeyNotKept as exc:  # its words are for people
        return refused("api_key", str(exc))
    # Empty: a job this provider has no model for, or memory that has its model already: left as it is.
    voice = values.get(VOICE, "")
    words = set_models(ctx, chat, listen or None, memory or None, voice if voice != VOICE_OFF else None)
    log.info(f"✅ AI key added — {name} · chat {chat}{f', listening {listen}' if listen else ''}"
             f"{f', memory {memory}' if memory else ''}", provider=pid)
    return SetupSaved(saved=True, done=_read_ai(ctx).done, said=words)


def set_models(ctx: Context, chat: str, listen: str | None, memory: str | None, voice: str | None = None) -> str:
    """The model for each thing Hiro does, saved, and what was set in words: Hiro's chat profile on ``chat``,
    listening on ``listen`` ('' = off), memory's model ``memory`` (MEMORY_LATER = none for now: long-term memory
    stays off, an optional item; memory itself stays on), its replies spoken with ``voice`` ('' = off).
    None leaves that one as it is. The one save for the AI item (``hiro setup``) and the welcome wizard's models
    screen. Memory's model is picked once: a memory that has one keeps it (the caller checks first, ``memory_locked``)."""
    catalog = get_model_catalog()
    job_models = recommended_job_models(
        catalog, AvailableModelsService(catalog, CredentialStore(ctx.path, ctx.workspace_id)))
    # One change through the preferences' one writer (the running core's copy, under its lock): a save made between
    # this read and this write is kept.
    said, listen, memory_on = preferences_runtime_for(ctx.path).change(
        lambda prefs: _set_models_on(prefs, chat, listen, memory, job_models, voice))
    words = ", ".join(said[:-1]) + f" and {said[-1]}" if len(said) > 1 else said[0]
    words += "."
    if not listen:
        words += " It won't understand voice messages for now."
    if not memory_on:
        words += " Long-term memory is off for now."
    return f"{words} You can change these on the AI Models & Profiles page."


def _set_voice_on(prefs: WorkspacePreferences, voice: str | None) -> VoiceChoice | None:
    """Hiro speaks with ``voice`` ('' = it doesn't; None, or the one it has: left as it is); the voice newly picked."""
    if voice is None or voice == picked_voice(prefs):
        return None
    catalog = get_model_catalog()
    choice = next((v for v in voice_choices(catalog, [voice.partition(":")[0]]) if v.value == voice), None)
    if voice and choice is None:
        raise ValueError(f"No voice {voice!r} in the catalog")  # both callers check it first
    pick_voice(prefs, choice, catalog)
    return choice


def _set_models_on(prefs: WorkspacePreferences, chat: str, listen: str | None, memory: str | None,
                   job_models: Mapping[str, str], voice: str | None = None) -> tuple[list[str], str, bool]:
    """``set_models``' change, made on ``prefs``: (what was set, in words; the listening model now, '' = off;
    long-term memory on)."""
    _pick_chat(prefs, chat, job_models)
    said = [f"Hiro chats with {_model_name(chat)}"]
    if listen is not None:
        pick_listen_model(prefs, listen or None)
    listens = picked_listen_profile(prefs)
    listen = listens.model if listens is not None else ""
    if listen:
        said.append(f"listens with {_model_name(listen)}")
    # No memory model now leaves memory as it is: only long-term memory waits for one, as an optional item
    picked = memory if memory and memory != MEMORY_LATER else None
    memory_on = prefs.memory.enabled and (bool(picked) or resolve_graphiti_embedder_model(prefs) is not None)
    if memory_on and picked and resolve_graphiti_embedder_model(prefs) is None:
        memory = picked
        profile_id = unique_profile_id(prefs.embedding.profiles, "memory")
        prefs.embedding.profiles[profile_id] = EmbeddingProfile(label="Memory", model=memory)
        prefs.graph.embedder_profile = profile_id
        prefs.memory.enabled = True  # its model is picked: memory is on
        said.append(f"remembers with {_model_name(memory)}")
    elif memory_on:
        said.append(f"remembers with {_model_name(resolve_graphiti_embedder_model(prefs) or memory or '')}")
    if (speaks := _set_voice_on(prefs, voice)) is not None:
        said.append(f"speaks with {speaks.label.split(' (')[0]}")
    return said, listen, memory_on


def memory_locked(ctx: Context) -> str | None:
    """The model memory already keeps what it learns with (None: none picked yet). It can't change here: another model
    can't read what memory keeps."""
    return resolve_graphiti_embedder_model(load_preferences(ctx.path))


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
    return SetupItem(id="name", title=f"Server name: {name}", level=SETUP_OPTIONAL, group=GROUP_NAME, done=True,
                     link=PageLink(app=CORE, path="/server"))


ITEMS: tuple[CoreItem, ...] = (
    CoreItem("owner", _read_owner, _save_owner),
    CoreItem("ai", _read_ai, _save_ai),
    _on_a_page("memory", "Memory", GROUP_TALKING, "/catalog?tab=uses",
               lambda ctx: _memory_ready(load_preferences(ctx.path))),
    _on_a_page("family", "Your family", GROUP_FAMILY, "/people", lambda ctx: len(list_people(ctx.path)) > 1),
    _on_a_page("phone", "The phone app", GROUP_REACH, "/devices", lambda ctx: bool(load_approved_devices(ctx.path))),
    _on_a_page("whatsapp", "WhatsApp", GROUP_REACH, "/extensions", _whatsapp_on),
    _on_a_page("voice", "Spoken replies", GROUP_HEAR, "/catalog?tab=voices", lambda ctx: _voice_ready(ctx)),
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
