import { GRAPH_ENGINE_MANIFEST } from '$lib/features/preferences/sections/graph-engine/graph-engine-manifest';
import { AGENT_MANIFEST } from '$lib/features/preferences/sections/agent-manifest';
import { KNOWLEDGE_MANIFEST } from '$lib/features/preferences/sections/knowledge/knowledge-manifest';
import { HIRO_MANIFEST } from '$lib/features/preferences/hiro/hiro-manifest';
import { MODELS_MANIFEST } from '$lib/features/preferences/sections/models-manifest';
import { FEATURES_MANIFEST } from '$lib/features/preferences/sections/features/features-manifest';
import { SKILLS_TOOLS_MANIFEST } from '$lib/features/preferences/sections/skills-tools/skills-tools-manifest';
import {
  manifestCardSections,
  manifestFieldPaths,
  manifestSections,
  type PrefTabManifest
} from '$lib/features/preferences/widgets/manifest/manifest-types';
import { isFeatureActive, type FeatureId } from '$lib/shell/features';
import { navItems } from '$lib/shell/nav';

/** Page-level preference tabs (`?tab=` on `/preferences`). */
export type PreferenceTabId = 'models' | 'hiro' | 'knowledge' | 'graph-engine' | 'agent' | 'skills-tools' | 'features';

export const DEFAULT_PREFERENCE_TAB: PreferenceTabId = 'models';

export const PREFERENCE_TABLIST_LABEL = 'Preference sections';

/** Intro paragraph shown above a tab's cards — a live section description or a static string. */
export type PrefTabIntro = { sectionKey: string } | { text: string };

/**
 * One page-level preference tab. Which tabs there are, their order, their names and the feature each follows are in the
 * admin's one list of pages (`lib/shell/nav.ts`), which the side menu's icons read too; `TAB_CONTENT` below adds what
 * each holds: its manifest, the intro paragraph, and any legacy `#hash` aliases.
 * Every per-tab map below (`PREFERENCE_TABS`, the html/panel ids, the manifest + legacy maps) is
 * DERIVED from it — adding a tab means one entry there and one here, not editing six parallel objects. The
 * `preferences-tab-map` test asserts `PREFERENCE_TAB_PATH_RULES` still routes every path to one tab.
 */
export type PrefTabDescriptor = {
  id: PreferenceTabId;
  label: string;
  /** Every tab is manifest-driven and renders via `PrefManifestTab` (Phase 7b step 5 removed the
   *  hand-rolled Model Profiles tab with the tuning profiles). */
  manifest: PrefTabManifest;
  /** Optional intro paragraph above the cards. */
  intro?: PrefTabIntro;
  /** Interactive header affordance rendered beside the intro (string key → widget in PrefManifestTab). */
  headerAction?: 'knowledgeBrowse';
  /** Extra legacy `#hash` aliases beyond the canonical `preferences-<id>` (from merged/removed tabs). */
  legacyAliases?: readonly string[];
  /**
   * When set, this tab (its strip button + cards + Settings-search hits) is only shown while that
   * feature is active (see features.ts). This is metadata only — the derived constants below stay
   * COMPLETE (the full catalog of tabs), so the tab-map/search invariants hold regardless of what's
   * currently exposed. Gating is applied at the render/search edge via `isPreferenceTabActive`.
   */
  feature?: FeatureId;
};

const TAB_CONTENT: Record<PreferenceTabId, Omit<PrefTabDescriptor, 'id' | 'label' | 'feature'>> = {
  models: {
    manifest: MODELS_MANIFEST,
    intro: { sectionKey: 'llm' },
    // Media settings were merged into the General tab; keep the legacy anchor working.
    legacyAliases: ['preferences-media']
  },
  // Its chat and voice profiles and its face are preferences; its photo, name and texts are its character's, saved by the
  // characters' routes (hiro/HiroTab.svelte draws both)
  hiro: { manifest: HIRO_MANIFEST },
  agent: {
    manifest: AGENT_MANIFEST,
    intro: { sectionKey: 'chat' },
    // Agent Memory tab was merged into the Agent tab; keep the legacy anchor working.
    legacyAliases: ['preferences-memory']
  },
  'graph-engine': {
    manifest: GRAPH_ENGINE_MANIFEST,
    intro: {
      text:
        'One Graphiti temporal-graph engine, shared by Agent Memory and Knowledge — these models ' +
        'and graph-search settings apply to both. (Whether Knowledge retrieval uses the graph is the ' +
        '"Graph backend" toggle on the Knowledge tab.) Changing the graph embedder re-indexes all ' +
        'graph data.'
    }
  },
  knowledge: {
    manifest: KNOWLEDGE_MANIFEST,
    intro: { sectionKey: 'knowledge' },
    headerAction: 'knowledgeBrowse'
  },
  'skills-tools': { manifest: SKILLS_TOOLS_MANIFEST },
  // The Reminders and limits tab was merged into the Features tab; keep the legacy anchor working.
  features: { manifest: FEATURES_MANIFEST, legacyAliases: ['preferences-reminders'] }
};

// Registry order (the menu's list) drives the tab strip order AND the page's field/section render order.
export const PREFERENCE_TAB_REGISTRY: readonly PrefTabDescriptor[] = (
  navItems.find((item) => item.path === '/preferences')?.tabs ?? []
).map((tab) => {
  const id = tab.id as PreferenceTabId;
  return { id, label: tab.label, feature: tab.ledger, ...TAB_CONTENT[id] };
});

// The html/panel ids follow a fixed convention (`preferences-tab-<id>` / `preferences-panel-<id>`),
// so they're derived — no hand-maintained id maps to drift from the registry.
export const PREFERENCE_TAB_IDS = Object.fromEntries(
  PREFERENCE_TAB_REGISTRY.map((tab) => [tab.id, `preferences-tab-${tab.id}`])
) as Record<PreferenceTabId, string>;

export const PREFERENCE_TAB_PANEL_IDS = Object.fromEntries(
  PREFERENCE_TAB_REGISTRY.map((tab) => [tab.id, `preferences-panel-${tab.id}`])
) as Record<PreferenceTabId, string>;

export const PREFERENCE_TABS: { id: PreferenceTabId; label: string }[] = PREFERENCE_TAB_REGISTRY.map(
  (tab) => ({ id: tab.id, label: tab.label })
);

// Feature gating (render/search edge only — the constants above stay complete). A tab tagged with a
// `feature` is shown only while that feature is active in the ledger (features.ts).
const TAB_FEATURE = new Map<PreferenceTabId, FeatureId>(
  PREFERENCE_TAB_REGISTRY.filter((tab) => tab.feature).map((tab) => [tab.id, tab.feature as FeatureId])
);

/** True when a preference tab should be shown (untagged tabs are always active). */
export function isPreferenceTabActive(tabId: PreferenceTabId): boolean {
  const feature = TAB_FEATURE.get(tabId);
  return !feature || isFeatureActive(feature);
}

// ---------------------------------------------------------------------------
// Path → tab assignment (Settings search / index)
// ---------------------------------------------------------------------------
//
// A field's TAB is a UI grouping, not a backend concept, so it lives here as data rather than in
// the schema. `tabForPreferencePath` resolves a dotted preference path to its tab by LONGEST
// matching prefix — so adding a field under an existing subtree (e.g. another `graph.*` knob) needs
// no change here; only a brand-new top-level subtree, or a field that belongs in a different tab
// than its subtree (like `graph.backend`, which renders on the Knowledge tab), needs an entry.
//
// The `preferences-tab-map` test asserts every editable schema path resolves to exactly one tab, so
// a newly added setting that no rule covers fails CI rather than silently dropping out of search.
const PREFERENCE_TAB_PATH_RULES: { prefix: string; tab: PreferenceTabId }[] = [
  { prefix: 'llm', tab: 'models' },
  // Who Hiro is, on the Hiro tab: the profile it chats with and the voice it speaks with
  { prefix: 'llm.chat_profile', tab: 'hiro' },
  { prefix: 'voice.hiro_profile', tab: 'hiro' },
  { prefix: 'voice.replies_with', tab: 'hiro' },
  { prefix: 'voice.emoji', tab: 'hiro' },
  { prefix: 'media', tab: 'models' },
  // A part that fails restarts: the General tab's Channels card.
  { prefix: 'channels', tab: 'models' },
  // Phase 7b: the spoken-clip cache size (General → Logs); voice.profiles / voice.uses are the Catalog's.
  { prefix: 'voice.clip_cache_mb', tab: 'models' },
  { prefix: 'memory', tab: 'agent' },
  // The chat retrieval-agent config is memory-engine-specific (not general chat), so it renders on
  // the shared Memory (graph-engine) tab, not the Agent tab — a longer-prefix override of `memory`.
  { prefix: 'memory.retrieval', tab: 'graph-engine' },
  { prefix: 'chat', tab: 'agent' },
  // What Hiro can do: its skills' and tools' switches
  { prefix: 'chat.skills_off', tab: 'skills-tools' },
  { prefix: 'chat.tools_enabled', tab: 'skills-tools' },
  { prefix: 'chat.tools_off', tab: 'skills-tools' },
  // The features the owner switches as a whole, each with all its settings, and the gate's limits on what they send
  { prefix: 'features', tab: 'features' },
  { prefix: 'reminders', tab: 'features' },
  { prefix: 'initiation', tab: 'features' },
  { prefix: 'limits', tab: 'features' },
  // Ground B, phase 4: whether the family's words stay in the logs, and the logs folder's size (General → Logs)
  { prefix: 'logs', tab: 'models' },
  // Hiro Row 1 - Body: how Hiro's feeling is picked, on the Hiro tab's Hiro's face card
  { prefix: 'feelings', tab: 'hiro' },
  { prefix: 'knowledge', tab: 'knowledge' },
  // Graph master switch is surfaced on the Knowledge tab, not the shared graph-engine tab.
  { prefix: 'graph.backend', tab: 'knowledge' },
  { prefix: 'graph', tab: 'graph-engine' }
];

// A rule matches a path when the path IS the prefix or sits under it on a dotted-segment boundary
// (so `graph` matches `graph.k_hop` but never a hypothetical `graphextra`).
function prefixMatchesPath(path: string, prefix: string): boolean {
  return path === prefix || path.startsWith(`${prefix}.`);
}

/**
 * Resolve a dotted preference path to the Settings tab that renders it (longest matching prefix
 * wins). Returns `null` for paths not surfaced on the Settings page (e.g. image-lab-only fields),
 * so callers building counts/navigation can skip them.
 */
export function tabForPreferencePath(path: string): PreferenceTabId | null {
  let best: { prefix: string; tab: PreferenceTabId } | null = null;
  for (const rule of PREFERENCE_TAB_PATH_RULES) {
    if (prefixMatchesPath(path, rule.prefix) && (!best || rule.prefix.length > best.prefix.length)) {
      best = rule;
    }
  }
  return best?.tab ?? null;
}

// ---------------------------------------------------------------------------
// Manifest-derived field order + section map (single source: the per-tab manifests)
// ---------------------------------------------------------------------------
//
// Each manifest-driven tab owns its field ORDER, card/section titles, and path→section map. We
// derive all of that straight from the manifests, so there is nothing to keep in sync with the
// section components: adding/reordering a field or renaming a card in a manifest updates the search
// index automatically. (`tabForPreferencePath` above stays a small prefix table —
// the subtree-ownership map that lets the per-manifest tests catch a field someone forgot to add to
// a manifest.)
function tabFieldPaths(tab: PrefTabDescriptor): readonly string[] {
  return manifestFieldPaths(tab.manifest);
}

function tabSectionTitles(tab: PrefTabDescriptor): readonly string[] {
  return manifestCardSections(tab.manifest);
}

// Field render order across the page: tab order, then each tab's manifest field order. Orders search
// arrow-nav to follow the visual top-to-bottom layout. DERIVED — the manifests are the single source.
export const PREFERENCE_FIELD_ORDER: readonly string[] = PREFERENCE_TAB_REGISTRY.flatMap(tabFieldPaths);

// Card/section titles in render order (tab order, then card order within each tab). Drives
// search-result section grouping/ordering. DERIVED from the manifests' card order.
export const PREFERENCE_SECTION_ORDER: readonly string[] =
  PREFERENCE_TAB_REGISTRY.flatMap(tabSectionTitles);

// path → section (card) title, merged across every manifest. Each path lives in exactly one tab, so
// the merge can't collide.
const PREFERENCE_SECTION_BY_PATH: Record<string, string> = {};
for (const tab of PREFERENCE_TAB_REGISTRY) {
  Object.assign(PREFERENCE_SECTION_BY_PATH, manifestSections(tab.manifest));
}

/**
 * Resolve a dotted preference path to its card/section title. Returns `null` for a path no manifest
 * surfaces (e.g. an editable field the UI intentionally doesn't render) — the search index treats a
 * null section as "not navigable" and omits it.
 */
export function sectionForPreferencePath(path: string): string | null {
  return PREFERENCE_SECTION_BY_PATH[path] ?? null;
}

// Legacy `#preferences-*` scroll anchors from the pre-tab layout. DERIVED — each tab's canonical
// `preferences-<id>` anchor plus any `legacyAliases` from merged/removed tabs.
export const LEGACY_PREFERENCE_HASH_TO_TAB: Record<string, PreferenceTabId> = Object.fromEntries(
  PREFERENCE_TAB_REGISTRY.flatMap((tab) => [
    [`preferences-${tab.id}`, tab.id] as const,
    ...(tab.legacyAliases ?? []).map((hash) => [hash, tab.id] as const)
  ])
);

export function preferenceTabQuery(tab: PreferenceTabId): string {
  if (tab === DEFAULT_PREFERENCE_TAB) return '';
  return `?tab=${tab}`;
}

export function preferenceTabHref(tab: PreferenceTabId, basePath = ''): string {
  return `${basePath}/preferences${preferenceTabQuery(tab)}`;
}

/** Migrate legacy `#preferences-*` scroll anchors to `?tab=` before tab prefs initialize. */
export function migrateLegacyPreferenceHash(): void {
  if (typeof window === 'undefined') return;
  const hash = window.location.hash.slice(1);
  if (!hash) return;
  const tab = LEGACY_PREFERENCE_HASH_TO_TAB[hash];
  if (!tab) return;
  const nextUrl = new URL(window.location.href);
  nextUrl.hash = '';
  if (tab !== DEFAULT_PREFERENCE_TAB) {
    nextUrl.searchParams.set('tab', tab);
  } else {
    nextUrl.searchParams.delete('tab');
  }
  window.history.replaceState(null, '', `${nextUrl.pathname}${nextUrl.search}`);
}
