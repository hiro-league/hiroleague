import { describe, expect, it } from 'vitest';
import type { ExtensionRow } from '$lib/api/extensions';
import { canStartAgain, carriedWords, countKinds, hasSettings, ofKinds, sortExtensions, statusOf, statusTime, versionWords } from './extension-rows';

function row(over: Partial<ExtensionRow>): ExtensionRow {
  return {
    extension_id: over.name ?? 'x',
    name: 'x',
    label: 'X',
    kind: 'app',
    version: '0.1.0',
    build: null,
    built_with: '',
    behind: null,
    needs_core: null,
    description: '',
    paired_at: null,
    last_seen: null,
    relays_chat: false,
    started_by_core: false,
    enabled: null,
    mandatory: false,
    has_settings: false,
    pairing: '',
    site: '',
    offers: [],
    uses: [],
    connected: true,
    connected_at: '2026-11-23T10:00:00Z',
    remote: null,
    linked: null,
    account: '',
    pending: false,
    waits: false,
    waiting_count: 0,
    ...over
  };
}

const whatsapp = row({ name: 'whatsapp', label: 'WhatsApp', kind: 'channel', started_by_core: true, enabled: true, has_settings: true, pairing: 'qr', linked: true });
const devices = row({ name: 'devices', label: 'Devices', kind: 'channel', started_by_core: true, enabled: true });
const home = row({ name: 'home', label: 'Home' });
const codehiro = row({ name: 'code', label: 'CodeHiro' });

describe('sortExtensions', () => {
  it('puts channels first, then apps, each by label', () => {
    expect(sortExtensions([home, whatsapp, codehiro, devices]).map((r) => r.name)).toEqual([
      'devices',
      'whatsapp',
      'code',
      'home'
    ]);
  });
});

describe('ofKinds and countKinds', () => {
  const rows = [whatsapp, devices, home];
  it('keeps every row when no kind is picked', () => {
    expect(ofKinds(rows, [])).toHaveLength(3);
  });
  it('keeps the kinds picked', () => {
    expect(ofKinds(rows, ['app']).map((r) => r.name)).toEqual(['home']);
    expect(ofKinds(rows, ['channel', 'app'])).toHaveLength(3);
  });
  it('counts each kind', () => {
    expect(countKinds(rows)).toEqual({ channel: 2, app: 1 });
  });
});

describe('statusOf', () => {
  it('says why a connection is down and since when, though its program runs', () => {
    const down = { ...whatsapp, linked: false, down_since: '2026-12-21T22:15:00Z', down_why: 'Update Hiro.' };
    expect(statusOf(down)).toEqual({ tone: 'error', text: 'Down: Update Hiro.' });
    expect(statusTime(down)).toEqual({ words: 'since', at: '2026-12-21T22:15:00Z' });
    expect(statusOf({ ...down, enabled: false }).text).toBe('Off');
  });
  it('says off before anything else', () => {
    expect(statusOf({ ...whatsapp, enabled: false, connected: false })).toEqual({ tone: 'off', text: 'Off' });
  });
  it('says not connected for an extension that is away', () => {
    expect(statusOf({ ...home, connected: false }).text).toBe('Not connected');
  });
  it("names a channel whose account isn't linked", () => {
    expect(statusOf({ ...whatsapp, linked: false })).toEqual({ tone: 'warn', text: 'Connected, not linked' });
  });
  it('says connected when all is well, an app included', () => {
    expect(statusOf(whatsapp).tone).toBe('ok');
    expect(statusOf(home)).toEqual({ tone: 'ok', text: 'Connected' });
  });
  it("names a channel's program the core is starting again, or gave up on", () => {
    const part = { since: '2026-12-03T10:00:00Z', next_at: null, exit_code: 1, restarts_allowed: 5 };
    const restarting = { ...part, state: 'restarting' as const, reason: 'it stopped on its own', restarts: 2 };
    const stopped = { ...part, state: 'stopped' as const, reason: 'gave up after 5 restarts in a row', restarts: 5 };
    expect(statusOf({ ...whatsapp, connected: false, part: restarting })).toEqual({ tone: 'warn', text: 'Restarting (2 of 5)' });
    expect(statusOf({ ...whatsapp, connected: false, part: stopped })).toEqual({
      tone: 'error',
      text: 'Stopped: gave up after 5 restarts in a row'
    });
    expect(statusOf({ ...whatsapp, enabled: false, part: stopped }).text).toBe('Off');
    const down = { ...part, state: 'down' as const, reason: 'it keeps stopping, tried every 600 s', restarts: 7 };
    expect(statusOf({ ...whatsapp, connected: false, part: down })).toEqual({
      tone: 'error',
      text: 'Down: it keeps stopping, tried every 600 s'
    });
  });
  it('offers Start again only on a channel the core runs that is down', () => {
    const part = { since: '2026-12-03T10:00:00Z', next_at: null, exit_code: 1, restarts_allowed: 5, restarts: 7 };
    const down = { ...part, state: 'down' as const, reason: 'it keeps stopping' };
    expect(canStartAgain({ ...whatsapp, part: down })).toBe(true);
    expect(canStartAgain({ ...whatsapp, part: { ...down, state: 'restarting' } })).toBe(false);
    expect(canStartAgain({ ...whatsapp, enabled: false, part: down })).toBe(false);
    expect(canStartAgain({ ...home, part: down })).toBe(false);
  });

  it('and to an installed app that is on and stopped, never to one switched off', () => {
    const stopped = { state: 'running', running: false };
    expect(canStartAgain({ ...home, enabled: true }, stopped)).toBe(true);
    expect(canStartAgain({ ...home, enabled: false }, stopped)).toBe(false);
    expect(canStartAgain({ ...home, enabled: true }, { ...stopped, running: true })).toBe(false);
    expect(canStartAgain({ ...home, enabled: true }, { ...stopped, state: 'upgrading' })).toBe(false);
  });
});

describe('statusTime', () => {
  it('gives when it connected, or when it was last seen, or nothing', () => {
    expect(statusTime(home)?.words).toBe('since');
    expect(statusTime({ ...home, connected: false, last_seen: '2026-11-22T10:00:00Z' })).toEqual({
      words: 'last seen',
      at: '2026-11-22T10:00:00Z'
    });
    expect(statusTime({ ...home, connected: false })).toBeNull();
  });
});

describe('hasSettings', () => {
  it('is true for a channel with a form or an account to link', () => {
    expect(hasSettings(whatsapp)).toBe(true);
    expect(hasSettings({ ...whatsapp, has_settings: false })).toBe(true);
  });
  it('is false for a channel with neither, and for an app', () => {
    expect(hasSettings(devices)).toBe(false);
    expect(hasSettings({ ...home, has_settings: true })).toBe(false);
  });
});

describe('versionWords', () => {
  it('says a release with its build, a dev build, and an older version by its numbers', () => {
    expect(versionWords(row({ version: '0.1.7+b12', build: 12 }))).toBe('0.1.7 · build 12');
    expect(versionWords(row({ version: '0.3.16.dev4+gabc.dirty' }))).toBe('0.3.16 dev');
    expect(versionWords(row({ version: '0.1.523+g1a2b3c4' }))).toBe('0.1.523');
  });
});

describe('carriedWords', () => {
  it('reads a release, a dev build and a version from before releases', () => {
    expect(carriedWords('0.3.0+b2')).toBe('0.3.0 · build 2');
    expect(carriedWords('0.3.1.dev19+g28586d616.dirty')).toBe('0.3.1 dev');
    expect(carriedWords('0.1.0')).toBe('0.1.0');
  });
});
