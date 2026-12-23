// The one list's rules: the order of its rows, the kind filter, what the Status column says, and which rows have
// a Settings panel. Pure, so the page and its tests share them.
import { numbersOf, releaseWords } from '$kit/components/version';
import type { ExtensionRow, InstallRow, PartHealth } from '$lib/api/extensions';

export type ExtensionKind = ExtensionRow['kind'];

/** Channels first (the family's chat), then apps; each by its label. */
export function sortExtensions(rows: ExtensionRow[]): ExtensionRow[] {
  return [...rows].sort((a, b) =>
    a.kind === b.kind ? a.label.localeCompare(b.label) : a.kind === 'channel' ? -1 : 1
  );
}

/** What the kind filter shows: every kind, or one. */
export type KindShown = 'all' | ExtensionKind;

export function ofKind(rows: ExtensionRow[], kind: KindShown): ExtensionRow[] {
  return kind === 'all' ? rows : rows.filter((row) => row.kind === kind);
}

export function countKinds(rows: ExtensionRow[]): Record<ExtensionKind, number> {
  return {
    channel: rows.filter((row) => row.kind === 'channel').length,
    app: rows.filter((row) => row.kind === 'app').length
  };
}

export type StatusLine = { tone: 'ok' | 'off' | 'warn' | 'error'; text: string };

/** What the Status column says: off, its program restarting or stopped (the core keeps a channel's program going),
 * not connected, its connection to its service down (why), connected but its account not linked, or connected. */
export function statusOf(row: ExtensionRow): StatusLine {
  if (row.enabled === false) return { tone: 'off', text: 'Off' };
  const part = partLine(row.part);
  if (part) return part;
  if (!row.connected) return { tone: 'warn', text: 'Not connected' };
  if (row.down_since) return { tone: 'error', text: `Down: ${row.down_why || 'not connected to its service'}` };
  if (row.linked === false) return { tone: 'warn', text: 'Connected, not linked' };
  return { tone: 'ok', text: 'Connected' };
}

/** A channel's program that isn't running, in words: restarting (which restart), down (past its restarts, still
 * tried), or stopped. Null while it runs, or when the core doesn't run it. */
export function partLine(part: PartHealth | null | undefined): StatusLine | null {
  if (part?.state === 'restarting') {
    return { tone: 'warn', text: `Restarting (${part.restarts} of ${part.restarts_allowed})` };
  }
  if (part?.state === 'down') return { tone: 'error', text: `Down: ${part.reason || 'it keeps stopping'}` };
  if (part?.state === 'stopped') return { tone: 'error', text: `Stopped: ${part.reason || 'it ended'}` };
  return null;
}

/** The time under the status: since its connection went down, since it connected, or when it was last seen. */
export function statusTime(row: ExtensionRow): { words: string; at: string } | null {
  if (row.connected && row.down_since) return { words: 'since', at: row.down_since };
  if (row.connected && row.connected_at) return { words: 'since', at: row.connected_at };
  if (row.last_seen) return { words: 'last seen', at: row.last_seen };
  return null;
}

/** Ground B, phase 6: a channel the core runs that is down offers Start again (its switch on, a fresh count). The
 * devices channel, which has no switch, included. So does an installed app that is on and whose service doesn't run. */
export function canStartAgain(row: ExtensionRow, installed: Pick<InstallRow, 'state' | 'running'> | null = null): boolean {
  if (installed) return row.enabled === true && installed.state === 'running' && installed.running === false;
  return row.started_by_core && row.enabled !== false && row.part?.state === 'down';
}

/** A row has a Settings panel when the core keeps its settings or it links an account; an app keeps its own. */
export function hasSettings(row: ExtensionRow): boolean {
  return row.started_by_core && (row.has_settings || row.pairing !== '');
}

/** Versioning: an extension's version as its row reads it: "0.1.7 · build 12" for a release, "0.3.16 dev" for a dev
 * build, the three numbers alone for a version the version rule didn't make ("0.1.0"). */
export function versionWords(row: Pick<ExtensionRow, 'version' | 'build'>): string {
  if (row.build !== null) return releaseWords(row);
  return /\.dev\d/.test(row.version) ? `${numbersOf(row.version)} dev` : numbersOf(row.version) || '—';
}

/** The same words for a version as carried alone ("0.3.0+b2", a package's or a changelog's): its build read from it. */
export const carriedWords = (version: string): string => {
  const build = version.match(/\+b(\d+)$/)?.[1];
  return versionWords({ version, build: build ? Number(build) : null });
};
