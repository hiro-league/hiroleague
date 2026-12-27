import { describe, expect, it } from 'vitest';
import type { LocalServerStatus, PlanToolStatus } from '$lib/api/ai';
import type { ActiveProviderRow } from '$lib/api/catalog';
import { inUse, keyStatus, providerRows, updatedText, type ProviderSources } from './provider-rows';

const NOW = new Date(2026, 11, 27, 15, 0).getTime();

const active = (id: string, over: Partial<ActiveProviderRow> = {}): ActiveProviderRow => ({
  provider_id: id,
  display_name: id,
  hosting: 'cloud',
  auth_method: 'api_key',
  available_model_count: 2,
  has_chat: true,
  has_tts: false,
  has_stt: false,
  has_embedding: false,
  has_rerank: false,
  has_decision: false,
  has_image_gen: false,
  key_status: 'saved',
  key_checked_at: null,
  key_ending: '',
  ...over
});

const server = (over: Partial<LocalServerStatus> = {}) =>
  ({ provider_id: 'lm_studio', base_url: 'http://x', models: [], state: 'down', configured: false, checked_at: null, error: "can't connect", ...over }) as LocalServerStatus;

const tool = (over: Partial<PlanToolStatus> = {}) =>
  ({ id: 'claude_code', name: 'Claude Code', installed: true, signed_in: false, attention: true, models: [], ...over }) as PlanToolStatus;

const sources = (over: Partial<ProviderSources> = {}): ProviderSources => ({
  providers: [],
  active: new Map(),
  stats: {},
  modelNames: {},
  servers: [],
  serversError: null,
  plans: [],
  plansError: null,
  planUpdates: null,
  used: () => false,
  ...over
});
const row = (s: Partial<ProviderSources>, id: string) => providerRows(sources(s)).find((r) => r.id === id)!;

describe('a cloud key', () => {
  it('works only when a check passed', () => {
    const checked = new Date(2026, 11, 27, 9, 5).toISOString();
    expect(keyStatus(undefined, NOW)).toMatchObject({ tone: 'off', words: 'Not connected' });
    expect(keyStatus(active('openai'), NOW)).toMatchObject({ tone: 'neutral', words: 'Key saved' });
    expect(keyStatus(active('openai', { key_status: 'works', key_checked_at: checked }), NOW)).toEqual({
      tone: 'ok',
      words: 'Key works',
      title: 'Key works, checked Today, 9:05 AM'
    });
    expect(keyStatus(active('openai', { key_status: 'refused', key_checked_at: checked }), NOW).tone).toBe('error');
  });

  it('fails when it was refused', () => {
    const providers = [{ id: 'openai', display_name: 'OpenAI', hosting: 'cloud' }];
    const refused = new Map([['openai', active('openai', { key_status: 'refused' })]]);
    expect(row({ providers, active: refused }, 'openai')).toMatchObject({ tab: 'cloud', failing: true, connected: true });
    expect(row({ providers }, 'openai')).toMatchObject({ failing: false, connected: false });
  });
});

describe('a local server', () => {
  it('that nobody set up and is not running is no problem', () => {
    const r = row({ servers: [server()] }, 'lm_studio');
    expect(r).toMatchObject({ tab: 'local', connected: false, failing: false });
    expect(r.status).toMatchObject({ tone: 'off', words: 'Not set up' });
  });

  it('that Hiro was set up to use warns when it stops', () => {
    const r = row({ servers: [server({ configured: true })] }, 'lm_studio');
    expect(r).toMatchObject({ connected: true, failing: true });
    expect(r.status).toMatchObject({ tone: 'warn', words: 'Not running' });
    expect(inUse(row({ servers: [server()], used: () => true }, 'lm_studio'))).toBe(true);
  });

  it('is Checking until read, then says it could not be', () => {
    expect(row({}, 'ollama').status.words).toBe('Checking…');
    expect(row({ serversError: 'no answer' }, 'ollama').status).toMatchObject({ words: 'Could not check', title: 'no answer' });
  });
});

describe('a plan tool', () => {
  it('warns when a profile runs on it and it is signed out', () => {
    expect(row({ plans: [tool()] }, 'claude_code')).toMatchObject({ tab: 'plan', failing: false, connected: false });
    expect(row({ plans: [tool()], used: (id) => id === 'claude_code' }, 'claude_code')).toMatchObject({ failing: true });
    const ending = row({ plans: [tool({ signed_in: true })] }, 'claude_code');
    expect(ending).toMatchObject({ failing: true, connected: true, status: { words: 'Sign-in ends soon' } });
    expect(row({ plans: [tool({ signed_in: true, attention: false })] }, 'claude_code').status).toMatchObject({ tone: 'ok', words: 'Signed in' });
  });
});

it('puts each provider in one tab, once', () => {
  const providers = [
    { id: 'openai', display_name: 'OpenAI', hosting: 'cloud' },
    { id: 'lm_studio', display_name: 'LM Studio (local)', hosting: 'local' },
    { id: 'claude_code', display_name: 'Claude Code', hosting: 'plan' },
    { id: 'local', display_name: 'Local (in-process)', hosting: 'local' }
  ];
  const built = active('local', { auth_method: 'local', hosting: 'local', has_chat: false, has_embedding: true, available_model_count: 6 });
  const rows = providerRows(sources({ providers, active: new Map([['local', built]]), plans: [tool()] }));
  expect(rows.map((r) => `${r.tab} ${r.id}`).sort()).toEqual(['cloud openai', 'local audio_cpp', 'local lm_studio', 'local local', 'local ollama', 'plan claude_code']);
  expect(rows.find((r) => r.id === 'audio_cpp')).toMatchObject({ kinds: ['tts'] });
  expect(rows.find((r) => r.id === 'local')).toMatchObject({ connected: true, dialog: null, models: 6, kinds: ['embedding'] });
});

it('says a day for the catalog, a moment for a check', () => {
  expect(updatedText('2026-11-08', NOW)).toBe('Nov 8');
  expect(updatedText(new Date(2026, 11, 27, 9, 5).toISOString(), NOW)).toBe('Today, 9:05 AM');
  expect(updatedText(null, NOW)).toBe('—');
});
