"""FastAPI routes for the Svelte-based Hiro Admin.

Routes call existing admin services rather than duplicating business logic.
Sub-routers live under ``admin_svelte.routes`` (including isolated SSE in ``events``).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from hirocli.domain.features import feature_active
from hirocli.admin_svelte.routes.ai import ai_router
from hirocli.admin_svelte.routes.search import search_router
from hirocli.admin_svelte.routes.voice import voice_router
from hirocli.admin_svelte.routes.auth import auth_router
from hirocli.admin_svelte.routes.setup import setup_router
from hirocli.admin_svelte.routes.catalog import catalog_router
from hirocli.admin_svelte.routes.channels import channels_router
from hirocli.admin_svelte.routes.characters import characters_router
from hirocli.admin_svelte.routes.chat_channels import chat_channels_router
from hirocli.admin_svelte.routes.config import config_router
from hirocli.admin_svelte.routes.devices import devices_router
from hirocli.admin_svelte.routes.events import events_router
from hirocli.admin_svelte.routes.extensions import extensions_router
from hirocli.admin_svelte.routes.installs import installs_router
from hirocli.admin_svelte.routes.install_steps import install_steps_router
from hirocli.admin_svelte.routes.https import https_router
from hirocli.admin_svelte.routes.gateways import gateways_router
from hirocli.admin_svelte.routes.graph_runs import graph_runs_router
from hirocli.admin_svelte.routes.image_lab import image_lab_router
from hirocli.admin_svelte.routes.knowledge import knowledge_router, knowledge_shared_router
from hirocli.admin_svelte.routes.langsmith import langsmith_router
from hirocli.admin_svelte.routes.logs import logs_router
from hirocli.admin_svelte.routes.memory import memory_graph_router, memory_router
from hirocli.admin_svelte.routes.jobs import jobs_router
from hirocli.admin_svelte.routes.mind_events import mind_events_router
from hirocli.admin_svelte.routes.person_memory import person_memory_router
from hirocli.admin_svelte.routes.reminders import reminders_router
from hirocli.admin_svelte.routes.metrics import metrics_router
from hirocli.admin_svelte.routes.people import people_router
from hirocli.admin_svelte.routes.preferences import preferences_router
from hirocli.admin_svelte.routes.problems import problems_router
from hirocli.admin_svelte.routes.providers import providers_router
from hirocli.admin_svelte.routes.runtime import runtime_router
from hirocli.admin_svelte.routes.sign_in_ways import sign_in_ways_router
from hirocli.admin_svelte.routes.web_search import web_search_router
from hirocli.admin_svelte.routes.workspaces import workspaces_router
from hirocli.admin_svelte.route_rules import require_rule

# Permissions phase 2: every route below answers by its rule (route_rules.py); a route with no rule, the owner only.
api_router = APIRouter(prefix="/api", tags=["hiro-admin"], dependencies=[Depends(require_rule)])
# The admin's own sign-in (Phase 6); every other route needs it (middleware in admin/run.py).
api_router.include_router(auth_router)
api_router.include_router(workspaces_router)
api_router.include_router(install_steps_router)
api_router.include_router(setup_router)  # Onboarding, phase 4: the welcome wizard and Getting started
# Feature-gated: the gateway (Hiro Gate relay) is remote-device connectivity only.
# Hidden for first public builds, its admin API is unmounted (Server "Gateways" tab
# + dashboard cards are hidden in the UI to match). gateways_router is exclusive to
# the gateway feature, so the whole router is gated (no shared-endpoint split).
if feature_active("gateway"):
    api_router.include_router(gateways_router)
api_router.include_router(graph_runs_router)
api_router.include_router(mind_events_router)  # the Events page (Hiro Row 1 - Mind A)
api_router.include_router(jobs_router)  # the Background work page (Ground B phase 10)
# Shared knowledge endpoints (embedder/reranker model mgmt, the graph viewer, the `/knowledge/events`
# SSE) are used by NON-gated features — Settings model pickers and the Memories graph tab — so they are
# ALWAYS mounted. See the router split in routes/knowledge.py.
api_router.include_router(knowledge_shared_router)
# Feature-gated: hiding Knowledge unmounts only its ADMIN endpoints (ingest/browse/search/documents) so
# the feature is unusable through the product, without taking down the shared endpoints above. Chat's
# knowledge retrieval follows the same switch (runtime/agent_manager.py: off, no knowledge branch).
if feature_active("knowledge"):
    api_router.include_router(knowledge_router)
api_router.include_router(memory_graph_router)
api_router.include_router(memory_router)
api_router.include_router(person_memory_router)  # What Hiro knows about a person (Hiro Row 1 - Mind B)
api_router.include_router(reminders_router)
api_router.include_router(config_router)
api_router.include_router(catalog_router)
api_router.include_router(providers_router)
api_router.include_router(preferences_router)
api_router.include_router(langsmith_router)  # Settings → General → Logs: the AI traces' switch and key
api_router.include_router(web_search_router)  # Settings → Skills and tools: the web search's key
# Feature-gated: when Image Lab is hidden in the feature ledger, its endpoints are
# not mounted at all, so the feature is genuinely unusable (not just hidden in the UI).
if feature_active("image_lab"):
    api_router.include_router(image_lab_router)
api_router.include_router(characters_router)
api_router.include_router(chat_channels_router)
# Generic channel admin (§5.3): list + per-channel status/pairing/config/install/
# enable-disable/actions for every channel plugin (WhatsApp, Telegram, …). Always
# mounted; per-channel visibility is gated in the UI nav by feature flag.
api_router.include_router(channels_router)
# Feature-gated: device pairing admin (exclusive to the devices channel). Hidden for
# first public builds — the admin's Devices page is dropped from its menu to match,
# and the devices channel itself is not spawned (see ensure_mandatory_devices_channel).
if feature_active("devices"):
    api_router.include_router(devices_router)
# Extensions: the one list of channel plugins and apps with live status, pairing codes,
# removal, the listen address and the core's test call. Always mounted.
api_router.include_router(installs_router)  # before extensions': /extensions/setup isn't an id
api_router.include_router(extensions_router)
api_router.include_router(problems_router)  # the critical bar and the dashboard's Needs attention card
# AI profiles, uses, Try it and local servers' models (Phase 7a: the Catalog's AI tabs). Always mounted.
api_router.include_router(ai_router)
api_router.include_router(voice_router)  # Phase 7b: voice profiles, voices, Try it
api_router.include_router(search_router)  # the extensions' embedding and reranking uses
# The family list, its roles and admin sign-ins (Phase 6). Always mounted.
api_router.include_router(people_router)
# People → Sign-in: the ways into HiroLeague, "Sign in with Home Assistant" an option the owner adds
api_router.include_router(sign_in_ways_router)
api_router.include_router(https_router)  # Settings → General → Https, and Set up this device
api_router.include_router(logs_router)
# Feature-gated: metrics_router is exclusive to the Metrics feature (only the Server-page Metrics
# subtab calls /metrics/*), so the whole router is gated — no shared-endpoint split needed.
if feature_active("metrics"):
    api_router.include_router(metrics_router)
api_router.include_router(runtime_router)
api_router.include_router(events_router)


def include_admin_svelte_api(app: Any) -> None:
    """Attach Svelte admin API routes to the admin FastAPI app."""
    app.include_router(api_router)
