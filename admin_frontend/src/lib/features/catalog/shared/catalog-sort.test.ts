import { describe, expect, it } from 'vitest';
import type { CatalogModelRow } from '$lib/api/catalog';
import { sortModels } from './catalog-sort';

function model(p: Partial<CatalogModelRow> & Pick<CatalogModelRow, 'id' | 'provider_id' | 'display_name' | 'model_kind'>): CatalogModelRow {
  return { ...p };
}

describe('sortModels', () => {
  const labels = { openai: 'OpenAI', anthropic: 'Anthropic' };

  it('sorts by provider label', () => {
    const rows = [
      model({ id: 'a', provider_id: 'anthropic', display_name: 'A', model_kind: 'chat' }),
      model({ id: 'o', provider_id: 'openai', display_name: 'O', model_kind: 'chat' })
    ];
    expect(sortModels(rows, 'provider', 'asc', labels).map((r) => r.id)).toEqual(['a', 'o']);
  });

  it('sorts by context window numerically', () => {
    const rows = [
      model({ id: 'big', provider_id: 'p', display_name: 'Big', model_kind: 'chat', context_window: 128000 }),
      model({ id: 'small', provider_id: 'p', display_name: 'Small', model_kind: 'chat', context_window: 8000 })
    ];
    expect(sortModels(rows, 'context', 'asc', labels).map((r) => r.id)).toEqual(['small', 'big']);
  });

  it('sorts by primary catalog kind', () => {
    const rows = [
      model({ id: 'tts', provider_id: 'p', display_name: 'T', model_kind: 'tts' }),
      model({ id: 'chat', provider_id: 'p', display_name: 'C', model_kind: 'chat', extra_kinds: ['stt'] })
    ];
    expect(sortModels(rows, 'kind', 'asc', labels).map((r) => r.id)).toEqual(['chat', 'tts']);
  });
});
