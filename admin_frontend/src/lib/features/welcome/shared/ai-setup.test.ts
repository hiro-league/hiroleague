import { describe, expect, it } from 'vitest';
import type { CatalogModelRow } from '$lib/api/catalog';
import { JOBS, modelsFor, picksReady, providerOf } from './ai-setup';

const models: CatalogModelRow[] = [
  { id: 'anthropic:claude', provider_id: 'anthropic', display_name: 'Claude', model_kind: 'chat' },
  { id: 'openai:gpt', provider_id: 'openai', display_name: 'GPT', model_kind: 'chat', extra_kinds: ['stt'] },
  { id: 'openai:transcribe', provider_id: 'openai', display_name: 'Transcribe', model_kind: 'stt' },
  { id: 'openai:embed', provider_id: 'openai', display_name: 'Embed', model_kind: 'embedding' }
];
const [chat, , listen] = JOBS;

describe('modelsFor', () => {
  it('lists a job’s kind of model, and those also valid for it', () => {
    expect(modelsFor(chat, models).map((m) => m.id)).toEqual(['anthropic:claude', 'openai:gpt']);
    expect(modelsFor(listen, models).map((m) => m.id)).toEqual(['openai:gpt', 'openai:transcribe']);
  });
});

describe('picksReady', () => {
  it('needs the chat model, and nothing else', () => {
    expect(picksReady({ chat: 'anthropic:claude', memory: null, listen: null }, ['anthropic'], models)).toBe(true);
    expect(picksReady({ chat: null, memory: 'openai:embed', listen: null }, ['openai'], models)).toBe(false);
  });

  it('refuses a model whose provider is not in use', () => {
    expect(providerOf('openai:embed', models)).toBe('openai');
    expect(picksReady({ chat: 'anthropic:claude', memory: 'openai:embed', listen: null }, ['anthropic'], models)).toBe(false);
  });
});
