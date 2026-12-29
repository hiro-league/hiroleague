/**
 * Side-effect-free helpers for Graph Runs admin UI (ledger list, run detail).
 * Kept separate from the Svelte components so formatting and parsing stay unit-testable.
 */
import { base } from '$app/paths';
import type { ChatChannelRow } from '$lib/api/chat-channels';
import type { CharacterRow } from '$lib/api/characters';
import type { GraphLedgerRow } from '$lib/api/graph-runs';
import { DISTINCT_EMPTY_VALUE } from '$kit/ui/distinct-options';
import { rowMatches } from '$kit/search/match';
import {
  formatAgentElapsedMs,
  formatTokenCount,
  formatUsdCostDisplay
} from '$lib/features/chat-channels/messages/agent-message-meta';
import { formatChatTimestamp } from '$lib/features/chat-channels/chat-datetime';

/** Admin logs search scopes by ``msg_id``, same value as ledger ``inbound_id`` (see docs/feedback.md). */
export function adminLogsUrlForInboundId(inboundId: string): string {
  const mid = String(inboundId ?? '').trim();
  return `${base}/logs?msg_id=${encodeURIComponent(mid)}`;
}

/**
 * Normalizes aggregate `status` for the toolbar dot (toolbar carries previews; grid omits status).
 * Add new branches here if the ledger introduces more terminal status slugs.
 */
export function runStatusDataValue(status: string): string {
  const s = String(status || '').trim().toLowerCase();
  if (s === 'completed') return 'completed';
  if (s === 'failed') return 'failed';
  if (s === 'cancelled' || s === 'canceled') return 'cancelled';
  if (s === 'skipped') return 'skipped';
  if (!s) return 'unknown';
  return 'other';
}

export const RUNS_TAB = 'runs' as const;
/** Either the ledger list (`RUNS_TAB`) or an opened run inspector keyed by its run id. */
export type ActivePane = typeof RUNS_TAB | string;

/** Standalone knowledge answer runs written by ``KnowledgeService.answer``. */
export const KNOWLEDGE_RUN_ID_PREFIX = 'knowledge-';

export const CHAT_RUN_ID_PREFIX = 'chat-';

/** Standalone L3 graph-ingest runs written by ``GraphIngestService.ingest_chunks``. */
export const GRAPH_INGEST_RUN_ID_PREFIX = 'graphiti_ingest-';

export type GraphRunKindFilter = '' | 'chat' | 'knowledge' | 'ingest';

export function isKnowledgeStandaloneRun(runId: string): boolean {
  return String(runId ?? '').trim().startsWith(KNOWLEDGE_RUN_ID_PREFIX);
}

export function isGraphIngestRun(runId: string): boolean {
  return String(runId ?? '').trim().startsWith(GRAPH_INGEST_RUN_ID_PREFIX);
}

export function isChatAgentRun(runId: string): boolean {
  return String(runId ?? '').trim().startsWith(CHAT_RUN_ID_PREFIX);
}

export function graphRunKindLabel(runId: string): string {
  // Check ingest before knowledge: both start with "knowledge" but the prefixes don't overlap
  // (``graphiti_ingest-`` vs ``knowledge-``); ordering is defensive, not load-bearing.
  if (isGraphIngestRun(runId)) return 'Ingest';
  if (isKnowledgeStandaloneRun(runId)) return 'Knowledge';
  if (isChatAgentRun(runId)) return 'Chat';
  return 'Other';
}

export function graphRunKindMatchesFilter(runId: string, filter: GraphRunKindFilter): boolean {
  if (!filter) return true;
  if (filter === 'ingest') return isGraphIngestRun(runId);
  if (filter === 'knowledge') return isKnowledgeStandaloneRun(runId);
  if (filter === 'chat') return isChatAgentRun(runId);
  return true;
}

/** URL-synced graph-runs ledger filter keys (`gr_*`). */
export const GRAPH_RUNS_FILTER_KEYS = [
  'gr_q',
  'gr_char',
  'gr_chan',
  'gr_status',
  'gr_kind'
] as const;
export type GraphRunsFilterKey = (typeof GRAPH_RUNS_FILTER_KEYS)[number];
export type GraphRunsFilterState = Record<GraphRunsFilterKey, string>;

export function graphRunsFiltersFromRecord(filters: GraphRunsFilterState): {
  previewSearch: string;
  filterCharacterId: string;
  filterChannelId: string;
  filterStatus: string;
  filterRunKind: GraphRunKindFilter;
} {
  return {
    previewSearch: filters.gr_q,
    filterCharacterId: filters.gr_char,
    filterChannelId: filters.gr_chan,
    filterStatus: filters.gr_status,
    filterRunKind: filters.gr_kind as GraphRunKindFilter
  };
}

/** Client-side ledger row filter (newest-first sort + 500-row cap). */
export function filterGraphRunsRows(
  rows: GraphLedgerRow[],
  filters: GraphRunsFilterState,
  opts?: { limit?: number }
): GraphLedgerRow[] {
  const {
    previewSearch: q,
    filterCharacterId: charF,
    filterChannelId: chanF,
    filterStatus: stF,
    filterRunKind: kindF
  } = graphRunsFiltersFromRecord(filters);
  const limit = opts?.limit ?? 500;

  const sorted = [...rows].sort((a, b) => Number(b.ts || 0) - Number(a.ts || 0));
  let filtered = sorted;

  if (kindF) {
    filtered = filtered.filter((r) => graphRunKindMatchesFilter(String(r.run_id ?? ''), kindF));
  }
  const charTrim = charF.trim();
  if (charTrim) {
    filtered = filtered.filter((r) => String(r.character_id ?? '').trim() === charTrim);
  }
  const chanTrim = chanF.trim();
  if (chanTrim) {
    const n = Number(chanTrim);
    if (Number.isFinite(n)) {
      filtered = filtered.filter((r) => r.chat_channel_id === n);
    }
  }
  if (stF) {
    if (stF === DISTINCT_EMPTY_VALUE) {
      filtered = filtered.filter((r) => !String(r.status ?? '').trim());
    } else {
      filtered = filtered.filter((r) => String(r.status ?? '').trim() === stF);
    }
  }
  const query = q.trim();
  if (query) {
    filtered = filtered.filter((r) =>
      rowMatches(r, query, (row) => [
        String(row.input_preview ?? ''),
        String(row.output_preview ?? '')
      ])
    );
  }
  return filtered.slice(0, limit);
}

export function isGraphNodeSubstep(nodeName: string): boolean {
  const node = String(nodeName ?? '');
  // `memory_recall/*` = the retrieval-loop sub-nodes (memory_recall/turn · /search · /rerank · /answer)
  // flushed under the `memory_recall` step when observability=trace. `graphiti_ingest/*` = the
  // Graphiti episode/per-operation ingest rows nested under `memory_ingest` (conversation memory) or
  // under a standalone KB ingest run. The `/` guards against matching a bare parent step.
  return (
    node.startsWith('tools/') ||
    node.startsWith('knowledge/') ||
    node.startsWith('memory_recall/') ||
    node.startsWith('graphiti_ingest/')
  );
}

/** Secondary strip: ledger list vs opened run inspectors. */
export const GRAPH_RUNS_SUBTAB_IDS = {
  browse: 'graph-runs-subtab-browse-list'
} as const;

/** Second-level tabs under the subtitle (browse vs open run inspectors). */
export const GRAPH_RUNS_SUBTAB_TABLIST_LABEL = 'Ledger and opened runs';

export const GRAPH_RUNS_PANEL_IDS = {
  runs: 'graph-runs-panel-runs',
  detail: 'graph-runs-panel-detail'
} as const;

/** First summary card: show at most this many characters of ``run_id`` (full id stays on hover). */
export const RUN_ID_FIRST_CARD_CHARS = 15;

/** HTML id fragment from run id (ledger ids may include characters unsafe for DOM ids). */
export function graphRunTabId(runId: string): string {
  return `graph-runs-tab-open-${runId.replace(/[^a-zA-Z0-9_-]/g, '_')}`;
}

/** Deep-link into Graph runs (now the Logs page's second tab) with a run open. */
export function graphRunPageUrl(runId: string): string {
  const trimmed = String(runId ?? '').trim();
  if (!trimmed) return '/logs?tab=runs';
  return `/logs?tab=runs&run=${encodeURIComponent(trimmed)}`;
}

/** Run-detail panes only — not the ledger list. */
export function isRunDetailPane(pane: ActivePane): boolean {
  return pane !== RUNS_TAB;
}

/** Short column titles for ledger keys (dense tables). */
export function fieldLabel(field: keyof GraphLedgerRow): string {
  const map: Partial<Record<keyof GraphLedgerRow, string>> = {
    ts: 'Time',
    run_id: 'Run',
    step_index: 'Step',
    sub_step: 'Sub',
    node: 'Node',
    node_attempt: 'Attempt',
    branch_index: 'Branch',
    status: 'Status',
    elapsed_ms: 'elapsed_ms',
    inbound_id: 'Inbound',
    chat_channel_id: 'Channel',
    device_id: 'Device',
    user_id: 'User',
    character_id: 'Character',
    provider: 'Provider',
    model: 'Model',
    input_tokens: 'In tok',
    output_tokens: 'Out tok',
    cached_input_tokens: 'Cached in',
    cache_write_5m_tokens: 'Kept 5 min',
    cache_write_1h_tokens: 'Kept 1 hour',
    reasoning_tokens: 'Reasoning',
    tts_chars: 'TTS chars',
    tts_text_tokens: 'TTS text tok',
    tts_audio_tokens: 'TTS audio tok',
    stt_audio_seconds: 'STT Seconds',
    stt_audio_tokens: 'STT audio tok',
    tts_audio_seconds: 'TTS Seconds',
    cost_usd: 'Cost',
    pricing_version: 'Pricing',
    decision_kind: 'Decision',
    decision_detail: 'Detail',
    error_code: 'Error',
    row_kind: 'Row kind',
    input_preview: 'Input preview',
    output_preview: 'Output preview',
    id: 'Row id'
  };
  return map[field] ?? String(field).replace(/_/g, ' ');
}

/** Matches ``AgentTokenCounter`` USD tiers (tieredDecimals in agent-message-meta). */
export function graphCostCell(n: number): string {
  const label = formatUsdCostDisplay(n);
  if (label) return label;
  if (n === 0) return '$0.00';
  return '—';
}

export function listRowCharacter(
  row: GraphLedgerRow,
  characterMap: Record<string, CharacterRow>,
  channelById: Map<number, ChatChannelRow>
): { name: string; photo: string | null } {
  if (isGraphIngestRun(String(row.run_id ?? ''))) {
    return { name: 'Graph ingest', photo: null };
  }
  if (isKnowledgeStandaloneRun(String(row.run_id ?? ''))) {
    return { name: 'Knowledge', photo: null };
  }
  const cid = String(row.character_id ?? '').trim();
  const cr = cid ? characterMap[cid] : undefined;
  const chan =
    row.chat_channel_id !== '' && typeof row.chat_channel_id === 'number'
      ? channelById.get(row.chat_channel_id)
      : undefined;
  const name = cr?.name?.trim() || chan?.character?.name?.trim() || (cid || '—');
  const photo = cr?.photo_data_url || chan?.photo_data_url || null;
  return { name, photo };
}

export function listRowChannelName(row: GraphLedgerRow, channelById: Map<number, ChatChannelRow>): string {
  if (isGraphIngestRun(String(row.run_id ?? '')) || isKnowledgeStandaloneRun(String(row.run_id ?? ''))) {
    return 'Admin';
  }
  if (row.chat_channel_id === '' || typeof row.chat_channel_id !== 'number') return '—';
  const ch = channelById.get(row.chat_channel_id);
  const n = ch?.name?.trim();
  if (n) return n;
  return `Channel ${row.chat_channel_id}`;
}

/** Trimmed run id for dense tables; full id on control ``title``. */
export function trimRunIdForList(runId: string): string {
  const s = String(runId || '').trim();
  if (s.length <= 18) return s;
  return `${s.slice(0, 10)}…${s.slice(-6)}`;
}

export function formatLedgerField(field: keyof GraphLedgerRow, row: GraphLedgerRow): string {
  const raw = row[field];
  if (raw === '' || raw === null || raw === undefined) return '—';
  if (field === 'step_index') {
    /* Nested rows show ``{step}.{sub_step}`` (e.g. ``4.1``) so substeps read as children of their step. */
    const sub = row.sub_step;
    return typeof sub === 'number' && Number.isFinite(sub) ? `${raw}.${sub}` : String(raw);
  }
  if (field === 'ts') {
    const n = typeof raw === 'number' ? raw : Number(raw);
    /* Match Messages tab clock line (same ``formatChatTimestamp`` path). */
    return Number.isFinite(n) ? formatChatTimestamp(new Date(n * 1000).toISOString()) : String(raw);
  }
  if (field === 'elapsed_ms') {
    const ms = typeof raw === 'number' ? raw : Number(raw);
    if (!Number.isFinite(ms)) return '—';
    const label = formatAgentElapsedMs(Math.trunc(ms));
    return label || '—';
  }
  if (field === 'cost_usd') {
    const n = typeof raw === 'number' ? raw : Number(raw);
    return Number.isFinite(n) ? graphCostCell(n) : String(raw);
  }
  if (
    field === 'input_tokens' ||
    field === 'output_tokens' ||
    field === 'cached_input_tokens' ||
    field === 'cache_write_5m_tokens' ||
    field === 'cache_write_1h_tokens' ||
    field === 'reasoning_tokens' ||
    field === 'tts_text_tokens' ||
    field === 'tts_audio_tokens' ||
    field === 'stt_audio_tokens'
  ) {
    const n = typeof raw === 'number' ? raw : Number(raw);
    if (!Number.isFinite(n)) return '—';
    return `${formatTokenCount(Math.max(0, Math.trunc(n)))} t`;
  }
  if (field === 'tts_chars') {
    const n = typeof raw === 'number' ? raw : Number(raw);
    if (!Number.isFinite(n)) return '—';
    return formatTokenCount(Math.max(0, Math.trunc(n)));
  }
  if (field === 'stt_audio_seconds' || field === 'tts_audio_seconds') {
    const n = typeof raw === 'number' ? raw : Number(raw);
    return Number.isFinite(n) ? n.toFixed(3) : String(raw);
  }
  return String(raw);
}

/**
 * Break a bounded preview onto multiple lines for readability. Our node previews join segments with
 * ` · ` (params / head) and ` | ` (results); the detail panel renders this with `white-space: pre-wrap`.
 */
export function previewMultiline(text: string): string {
  return String(text ?? '')
    .split(' | ')
    .join('\n')
    .split(' · ')
    .join('\n');
}

export function formatCost(value: number | ''): string {
  if (value === '') return '—';
  const n = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(n)) return '—';
  return graphCostCell(n);
}

/** Duration / fractional seconds — ledger STT/TTS audio fields. */
export function formatSecondsCardValue(raw: number | ''): string {
  if (raw === '' || raw === null || raw === undefined) return '—';
  const n = typeof raw === 'number' ? raw : Number(raw);
  if (!Number.isFinite(n)) return '—';
  return `${n.toFixed(3)} s`;
}

/** Token totals on aggregate row — tiered counts match chat ``AgentTokenCounter``. */
export function formatTokenCardValue(raw: number | ''): string {
  if (raw === '' || raw === null || raw === undefined) return '—';
  const n = typeof raw === 'number' ? raw : Number(raw);
  if (!Number.isFinite(n)) return '—';
  return formatTokenCount(Math.max(0, Math.trunc(n)));
}
