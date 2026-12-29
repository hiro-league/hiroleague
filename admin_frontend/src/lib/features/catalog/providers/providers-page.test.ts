import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('$lib/api/catalog', () => ({
  addEnvKeys: vi.fn(),
  addProviderApiKey: vi.fn(),
  checkProviderKey: vi.fn(),
  listAddableProviders: vi.fn(),
  listEnvKeys: vi.fn(),
  removeProvider: vi.fn()
}));

// The kit's Resource loads inside a component; here it holds its answer from the start
vi.mock('$kit/state/resource.svelte', () => ({
  Resource: class {
    data = [{ id: 'cloudflare', requires_account_id: true }];
    reload = async () => {};
  }
}));

import * as api from '$lib/api/catalog';
import type { AiController } from '../ai/ai-controller.svelte';
import type { CatalogController } from '../state/catalog-controller.svelte';
import { ProvidersPage } from './providers-page.svelte';

const provider = (id: string, name: string) => ({ id, display_name: name, hosting: 'cloud' });
const key = (id: string) => ({ provider_id: id, auth_method: 'api_key', key_status: 'saved', key_checked_at: null, key_ending: '9876' });

let p: ProvidersPage;
const load = vi.fn(async () => {});

beforeEach(() => {
  vi.clearAllMocks();
  const catalog = {
    allProviders: [provider('openai', 'OpenAI'), provider('cohere', 'Cohere'), provider('cloudflare', 'Cloudflare')],
    activeProvidersStore: { rowsByProviderId: new Map([['openai', key('openai')]]), load },
    catalogModelStatsByProvider: { openai: { count: 9, kinds: ['chat'] }, cohere: { count: 2, kinds: ['rerank'] } },
    catalogModelDisplayNames: {}
  } as unknown as CatalogController;
  const ai = { servers: [], plans: [], serversError: null, plansError: null, planUpdates: null, profilesOnProvider: () => [] } as unknown as AiController;
  p = new ProvidersPage(catalog, ai);
});

const row = (id: string) => p.rows.find((r) => r.id === id)!;

describe('the table', () => {
  it('starts with what is connected, and sorts every row by its models', () => {
    expect(p.shown('cloud').map((r) => r.id)).toEqual(['openai']);
    p.show = 'all';
    expect(p.shown('cloud').map((r) => r.name)).toEqual(['Cloudflare', 'Cohere', 'OpenAI']);
    p.sorter.toggle('models');
    expect(p.shown('cloud').at(-1)?.id).toBe('cloudflare');
  });
});

describe('adding a provider', () => {
  beforeEach(() => p.add());

  it('starts on one with no key, and lists those with one too', () => {
    expect(p.dialogId).toBe('cloudflare');
    expect(p.entering).toBe(true);
    expect(p.choices.map((c) => c.label)).toEqual(['Cloudflare', 'Cohere', 'OpenAI · Key saved']);
  });

  it('shows the key of one that has it, and replaces it only on request', () => {
    p.pick('openai');
    expect(p.dialogKey?.key_ending).toBe('9876');
    expect(p.entering).toBe(false);
    p.replace();
    expect(p.entering).toBe(true);
    p.pick('cohere');
    expect(p.entering).toBe(true);
  });
});

describe('replacing a key', () => {
  beforeEach(() => {
    p.open(row('openai'));
    p.replace();
    p.apiKey = ' made-up ';
  });

  it('keeps the dialog open with why when the provider refuses it', async () => {
    vi.mocked(api.addProviderApiKey).mockResolvedValue({ provider_id: 'openai', stored: false, key: 'refused', words: 'OpenAI refused this key.' });
    await p.save();
    expect(api.addProviderApiKey).toHaveBeenCalledWith('openai', 'made-up', '', true);
    expect(p.work.error).toBe('OpenAI refused this key.');
    expect(p.unclear).toBe('');
    expect(p.dialogOpen).toBe(true);
  });

  it('may be saved unchecked only once the provider could not be asked', async () => {
    vi.mocked(api.addProviderApiKey).mockResolvedValueOnce({ provider_id: 'openai', stored: false, key: 'unclear', words: "OpenAI can't be reached." });
    await p.save();
    expect(p.unclear).toBe("OpenAI can't be reached.");
    expect(p.work.error).toBe('');
    vi.mocked(api.addProviderApiKey).mockResolvedValueOnce({ provider_id: 'openai', stored: true, key: 'unchecked', words: '' });
    await p.save(false);
    expect(api.addProviderApiKey).toHaveBeenLastCalledWith('openai', 'made-up', '', false);
    expect(p.dialogOpen).toBe(false);
    expect(p.apiKey).toBe('');
  });

  it('forgets the typed key when it closes', () => {
    p.close();
    expect(p.apiKey).toBe('');
  });
});

it('asks for the account id only where one is needed', () => {
  p.open(row('cohere'));
  p.apiKey = 'x';
  expect(p.canSave).toBe(true);
  p.open(row('cloudflare'));
  p.apiKey = 'x';
  expect(p.needsAccount).toBe(true);
  expect(p.canSave).toBe(false);
  p.accountId = 'a';
  expect(p.canSave).toBe(true);
});

describe('the environment', () => {
  beforeEach(async () => {
    vi.mocked(api.listEnvKeys).mockResolvedValue([
      { provider_id: 'cohere', display_name: 'Cohere', env: 'COHERE_API_KEY' },
      { provider_id: 'cloudflare', display_name: 'Cloudflare', env: 'CLOUDFLARE_API_TOKEN' }
    ]);
    await p.scan();
  });

  it('adds only what is ticked', async () => {
    p.pickEnv('cloudflare', false);
    vi.mocked(api.addEnvKeys).mockResolvedValue([{ provider_id: 'cohere', stored: true, key: 'works', words: '' }]);
    await p.addEnv(p.envPicked);
    expect(api.addEnvKeys).toHaveBeenCalledWith(['cohere'], true);
    expect(p.envOpen).toBe(false);
  });

  it('keeps the ones not saved, a refused one no longer ticked', async () => {
    vi.mocked(api.addEnvKeys).mockResolvedValue([
      { provider_id: 'cohere', stored: false, key: 'refused', words: 'Refused.' },
      { provider_id: 'cloudflare', stored: false, key: 'unclear', words: 'No answer.' }
    ]);
    await p.addEnv(p.envPicked);
    expect(p.envOpen).toBe(true);
    expect(p.envPicked).toEqual(['cloudflare']);
    expect(p.envUnclear).toEqual(['cloudflare']);
  });
});
