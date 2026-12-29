// The rows of the Providers tabs (Cloud, Local, Plan), one shape for all three, so each table sorts and filters every
// row it has: from the catalog, the keys and addresses kept, the local servers' check and the plan tools. Pure.
import type { LocalServerStatus, PlanToolStatus, PlanUpdates } from '$lib/api/ai';
import type { ActiveProviderRow, CatalogProviderFreeOffer, CatalogProviderRow } from '$lib/api/catalog';
import { dateTime, dayOf, shortDate } from '$kit/format/time';
import type { DotTone } from '$kit/ui/status-dot.svelte';
import { LOCAL_SERVER_IDS, LOCAL_SERVER_KIND_LABELS, planToolStatus, serverStatus, SPEECH_SERVER_IDS } from '../ai/ai-profile-rules';
import type { CatalogProviderModelStats } from '../state/catalog-controller.svelte';

export type ProviderTab = 'cloud' | 'local' | 'plan';

export interface ProviderStatus {
  tone: DotTone;
  /** Under the name. */
  words: string;
  /** The whole of it, on hover. */
  title: string;
}

export interface ProviderRow {
  id: string;
  tab: ProviderTab;
  name: string;
  status: ProviderStatus;
  /** Hiro can use it, or was set up to. */
  connected: boolean;
  /** Something Hiro counts on here doesn't work now: the tab's warning dot, and never hidden by Connected. */
  failing: boolean;
  models: number | null;
  kinds: string[];
  recommended: { kind: string; name: string; id: string }[];
  /** When its catalog entry, its check or its tool was last brought up to date, as sent. */
  updatedAt: string | null;
  offers: CatalogProviderFreeOffer[];
  /** Which dialog its button opens; null = built in, nothing to set. */
  dialog: 'key' | 'server' | 'plan' | null;
}

export interface ProviderSources {
  providers: readonly CatalogProviderRow[];
  active: ReadonlyMap<string, ActiveProviderRow>;
  stats: Readonly<Record<string, CatalogProviderModelStats>>;
  modelNames: Readonly<Record<string, string>>;
  servers: readonly LocalServerStatus[];
  /** Why the servers couldn't be read; null while they were, or weren't yet. */
  serversError: string | null;
  plans: readonly PlanToolStatus[];
  plansError: string | null;
  planUpdates: PlanUpdates | null;
  /** An AI profile runs on it. */
  used: (providerId: string) => boolean;
}

const CHECKING: ProviderStatus = { tone: 'off', words: 'Checking…', title: 'Checking…' };
const unread = (error: string | null): ProviderStatus =>
  error ? { tone: 'off', words: 'Could not check', title: error } : CHECKING;

/** What is known of a cloud provider's key, and no more: only a check that passed says it works. */
export function keyStatus(active: ActiveProviderRow | undefined, now: number = Date.now()): ProviderStatus {
  if (!active) return { tone: 'off', words: 'Not connected', title: 'Not connected' };
  const checked = active.key_checked_at ? dateTime(active.key_checked_at, { now }) : '';
  switch (active.key_status) {
    case 'works':
      return { tone: 'ok', words: 'Key works', title: `Key works, checked ${checked}` };
    case 'refused':
      return { tone: 'error', words: 'Key refused', title: `Key refused, checked ${checked}` };
    case 'saved':
      return { tone: 'neutral', words: 'Key saved', title: checked ? `Key saved, last checked ${checked}` : 'Key saved, not checked' };
    default:
      return { tone: 'neutral', words: 'Connected', title: 'Connected' };
  }
}

function cloudRow(p: CatalogProviderRow, s: ProviderSources): ProviderRow {
  const active = s.active.get(p.id);
  const stats = s.stats[p.id];
  return {
    id: p.id,
    tab: 'cloud',
    name: p.display_name,
    status: keyStatus(active),
    connected: !!active,
    failing: active?.key_status === 'refused',
    models: stats?.count ?? active?.available_model_count ?? null,
    kinds: stats?.kinds ?? kindsOf(active),
    recommended: Object.entries(p.recommended_models ?? {}).map(([kind, id]) => ({ kind, id, name: s.modelNames[id] ?? id })),
    updatedAt: p.metadata_updated_at ?? null,
    offers: p.free_offers ?? [],
    dialog: 'key'
  };
}

/** The servers in the home (LM Studio, Ollama, audio.cpp), as they answered the last check. Never set up and not running is no problem; one Hiro was set
 * up to use is. */
function serverRow(id: string, s: ProviderSources): ProviderRow {
  const server = s.servers.find((x) => x.provider_id === id);
  const loaded = server?.models.find((m) => m.loaded || m.loaded_by_core);
  const up = server?.state === 'up';
  const expected = !!server && (server.configured || s.used(id));
  const failing = expected && !up && server.state !== 'unknown';
  return {
    id,
    tab: 'local',
    name: s.providers.find((p) => p.id === id)?.display_name ?? `${LOCAL_SERVER_KIND_LABELS[id]} (local)`,
    status: server ? serverWords(server, expected) : unread(s.serversError),
    connected: up || !!server?.configured,
    failing,
    models: server ? server.models.length : null,
    kinds: [SPEECH_SERVER_IDS.has(id) ? 'tts' : 'chat'],
    recommended: loaded ? [{ kind: 'loaded', name: loaded.display_name || loaded.name, id: loaded.id }] : [],
    updatedAt: server?.checked_at ?? null,
    offers: [],
    dialog: 'server'
  };
}

function serverWords(server: LocalServerStatus, expected: boolean): ProviderStatus {
  const { tone, title } = serverStatus(server);
  if (server.state === 'up') return { tone, words: 'Running', title };
  if (server.state === 'unknown') return { tone: 'off', words: 'Not checked yet', title };
  if (!expected) return { tone: 'off', words: 'Not set up', title };
  return { tone: 'warn', words: server.state === 'down' ? 'Not running' : 'No address', title };
}

/** Claude Code and Codex: signed in, or not. Signed out while a profile runs on it is a problem. */
function planRow(tool: PlanToolStatus, s: ProviderSources): ProviderRow {
  const { tone, word, title } = planToolStatus(tool);
  const lost = !tool.signed_in && s.used(tool.id);
  const words = { 'expires soon': 'Sign-in ends soon' }[word] ?? word.charAt(0).toUpperCase() + word.slice(1);
  return {
    id: tool.id,
    tab: 'plan',
    name: tool.name,
    status: { tone: lost ? 'warn' : tone, words, title },
    connected: tool.signed_in,
    failing: lost || (tool.signed_in && tool.attention),
    models: tool.models.length,
    kinds: ['chat'],
    recommended: tool.models.slice(0, 1).map((m) => ({ kind: 'chat', name: m.name, id: `${tool.id}:${m.id}` })),
    updatedAt: s.planUpdates?.last_run ?? null,
    offers: [],
    dialog: 'plan'
  };
}

/** What comes with Hiro and runs inside it. */
function builtInRow(p: CatalogProviderRow, s: ProviderSources): ProviderRow {
  const row = cloudRow(p, s);
  const active = s.active.get(p.id);
  // Its models are the core's own list, not the catalog's
  return {
    ...row,
    tab: 'local',
    status: { tone: 'ok', words: 'Built in', title: 'Built in' },
    models: active?.available_model_count ?? row.models,
    kinds: active ? kindsOf(active) : row.kinds,
    dialog: active && active.auth_method !== 'local' ? 'key' : null
  };
}

function kindsOf(active: ActiveProviderRow | undefined): string[] {
  if (!active) return [];
  const has: [string, boolean][] = [
    ['chat', active.has_chat],
    ['tts', active.has_tts],
    ['stt', active.has_stt],
    ['embedding', active.has_embedding],
    ['image_gen', active.has_image_gen],
    ['rerank', active.has_rerank],
    ['decision', active.has_decision]
  ];
  return has.filter(([, on]) => on).map(([kind]) => kind);
}

/** Every provider, each in its tab, in no order. */
export function providerRows(s: ProviderSources): ProviderRow[] {
  const servers = new Set<string>(LOCAL_SERVER_IDS);
  const tools = new Set(s.plans.map((t) => t.id));
  const rows: ProviderRow[] = [];
  for (const p of s.providers) {
    if (servers.has(p.id) || tools.has(p.id)) continue;
    if (p.hosting === 'plan') {
      // In the catalog, and not read from the core yet
      rows.push({ ...cloudRow(p, s), tab: 'plan', status: unread(s.plansError), connected: false, failing: false, dialog: null });
    } else rows.push(p.hosting === 'local' ? builtInRow(p, s) : cloudRow(p, s));
  }
  return [...rows, ...LOCAL_SERVER_IDS.map((id) => serverRow(id, s)), ...s.plans.map((t) => planRow(t, s))];
}

/** What Connected shows: what works, and what should. */
export const inUse = (row: ProviderRow) => row.connected || row.failing;

/** "Dec 24" for a day of the catalog, "Today, 3:05 PM" for a check or an update. */
export function updatedText(at: string | null, now: number = Date.now()): string {
  if (!at) return '—';
  return at.length === 10 ? shortDate(dayOf(at), false, now) : dateTime(at, { now });
}
