"""Feature ledger — the single source of truth for which features are exposed.

This is the one place that decides whether a feature is wired into the running
admin UI, its HTTP API, and the CLI. Flip ``active`` and commit; the change shows
up in ``git diff`` and is reviewed in the PR.

    active = True   -> feature is wired in and usable.
    active = False  -> hidden everywhere (nav, routes, API, CLI) and NOT usable.
                       The code stays in the repo; a contributor flips this to
                       True on their branch to work on it, and only merges the
                       flip once the feature is ready for everyone.

The frontend reads a generated copy of this ledger. After editing, regenerate it:

    (from admin_frontend/)  npm run gen:features
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class FeatureSpec:
    """One gate-able feature. ``id`` is the stable key used by nav items, route
    guards, API mounts, and CLI registration to look the feature up."""

    id: str
    label: str
    active: bool
    note: str = ""
    # The owner may switch it on or off as a whole in Settings (``prefs.features.off``), at run time: off, it grants
    # nothing to anyone, the owner included (``feature_on``)
    owner_switch: bool = False


# ---------------------------------------------------------------------------
# The ledger. One entry per gate-able feature (alphabetical by id). A feature
# listed here with active=False is hidden; a feature not listed here is treated
# as always-active (see feature_active).
# ---------------------------------------------------------------------------
_FEATURES: tuple[FeatureSpec, ...] = (
    FeatureSpec(
        id="characters",
        label="Characters",
        # Several characters beside Hiro: the Characters page, where they are added, changed and removed, and every
        # place of the admin that picks or names one (Graph runs, Memories, a channel's default character). While
        # hidden, Hiro is the only character and is edited in Settings, Hiro. Purely a surface gate: the characters'
        # routes (Settings and the pages that show Hiro's name and photo read them) and the `hiro character` commands
        # don't depend on it, and nothing stored changes.
        active=False,
        note="Several characters beside Hiro: the Characters page and the places that pick one.",
    ),
    FeatureSpec(
        id="chat_channels",
        label="Chat channels",
        # Several chats of one person with the same character (one per topic) — the
        # Chats page's Channels tab, where they are added, renamed and removed. Hidden
        # until Hiro knows its channels apart: today it isn't told which one it is in.
        # Purely a surface gate: each person's own chat, the chats' routes (the Chats
        # page's messages read them) and Hiro's channel tools don't depend on it.
        active=False,
        note="Several chats with the same character: the Chats page's Channels tab.",
    ),
    FeatureSpec(
        id="devices",
        label="Devices",
        # Device pairing + the mandatory "devices" channel: phones and the device web
        # app chat with Hiro through the gateway (Hiro Gate relay). Unlike the other
        # flags this one also gates RUNTIME behavior: when on, the core runs its own
        # gateway beside it (runtime/builtin_gateway.py, unless the workspace names a
        # gateway run elsewhere) and spawns the devices channel, which connects to it;
        # when off, neither runs. Admin chat + WhatsApp never depend on it.
        active=True,
        note="Device pairing + the mandatory gateway-backed devices channel.",
    ),
    FeatureSpec(
        id="gateway",
        label="Gateway",
        # Managing gateways run apart from the core (hirogate instances: an
        # off-LAN relay on another machine) — the Server-page "Gateways" tab +
        # dashboard gateway cards. Purely a surface gate. Device chat doesn't need
        # it: with `devices` on, the core runs its own gateway beside it.
        active=False,
        note="Managing hirogate instances run apart from the core.",
    ),
    FeatureSpec(
        id="image_lab",
        label="Image Lab",
        # Text-to-image playground — stage 1 only (no agent attach flow yet),
        # hidden from users until it is more complete.
        active=False,
        note="Text-to-image playground over the generate_image tool.",
    ),
    FeatureSpec(
        id="initiation",
        label="Initiation",
        # Hiro starts a conversation by itself (Hiro Row 1 - Mind B): the wakes that decide it, each person's first
        # message, and their view on the Conversation journeys page. The owner switches it as a whole: off, no wake
        # is planned or run, no AI call is made and nothing Hiro started is sent. The two memories and the skills are
        # not behind it: they follow memory's own setting.
        active=True,
        note="Hiro starts a conversation by itself: the wakes that decide it, and their view on the Conversation "
             "journeys page.",
        owner_switch=True,
    ),
    FeatureSpec(
        id="knowledge",
        label="Knowledge",
        # Knowledge base admin (ingest/browse/search) — retrieval quality still
        # immature; hide it until it is more complete. Gates the admin UI/CLI/API
        # AND the agent's runtime retrieval: when inactive, agent_manager
        # ._build_knowledge_subgraph returns None so the chat graph omits the
        # knowledge branch entirely (no per-turn rewrite call). A RUNTIME gate.
        active=False,
        note="Workspace knowledge base ingest/browse/search admin.",
    ),
    FeatureSpec(
        id="metrics",
        label="Metrics",
        # Server resource metrics (CPU/memory/disk/network) — the Metrics subtab on
        # the Server page + `hiro metrics` CLI. Hidden until it is more complete.
        active=False,
        note="Server resource metrics (CPU/memory/disk/network).",
    ),
    FeatureSpec(
        id="reminders",
        label="Reminders",
        # Each person's reminders (Hiro Row 1 - Mind A): the Reminders page, Hiro's reminders tools, sending them at
        # their time and the reminder agent's next looks. The owner switches it as a whole; nothing per part.
        active=True,
        note="Reminders: the page, Hiro's tools, sending and the reminder agent.",
        owner_switch=True,
    ),
    FeatureSpec(
        id="ui_kit",
        label="UI kit",
        # The shared UI kit's gallery + Theme designer, shown inside the admin. A pure
        # frontend page (no API behind it); active so the owner/admin can design a theme.
        active=True,
        note="The shared UI kit's components and theme, as deployed",
    ),
    # WhatsApp is no feature of its own: every channel plugin is a row of the admin's
    # Extensions page, its Settings drawn from its declared schema + capabilities (§5.5).
    # No per-channel flag.
)

FEATURES: dict[str, FeatureSpec] = {f.id: f for f in _FEATURES}


def feature_active(feature_id: str) -> bool:
    """True when the feature is exposed and usable.

    Unknown ids default to ``True`` (fail-open): only features explicitly listed
    in the ledger can be hidden, so a typo in a gate call never silently hides a
    live feature. The frontend ``isFeatureActive`` mirrors this rule.
    """
    spec = FEATURES.get(feature_id)
    return spec.active if spec is not None else True


def owner_off(switched_off: Iterable[str]) -> frozenset[str]:
    """The features the owner switched off (``prefs.features.off``) that the ledger lets them switch; any other id
    is ignored."""
    return frozenset(f for f in switched_off if (spec := FEATURES.get(f)) is not None and spec.owner_switch)


def feature_on(feature_id: str, switched_off: Iterable[str]) -> bool:
    """The one check for a feature: the ledger has it active and the owner hasn't switched it off. Hiro's tools, the
    admin's routes and pages, and the feature's background work all follow it."""
    return feature_active(feature_id) and feature_id not in owner_off(switched_off)


def feature_registry() -> dict[str, dict[str, object]]:
    """Serializable ledger for codegen (frontend ``feature-registry.json``)."""
    return {
        f.id: {"label": f.label, "active": f.active, "note": f.note, "owner_switch": f.owner_switch}
        for f in _FEATURES
    }
