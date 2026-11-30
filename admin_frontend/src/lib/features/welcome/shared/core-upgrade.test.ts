import { describe, expect, it } from 'vitest';
import type { SetupItem } from '$lib/api/setup';
import { newCoreItems } from './core-upgrade';

const item = (id: string, done: boolean, level: 'needed' | 'optional' = 'needed'): SetupItem => ({
  id, level, done, title: id, group: '', fields: [], link: { app: null, path: '' }, next: null
});

describe('newCoreItems', () => {
  it('is the first open while about you or the AI is left', () => {
    expect(newCoreItems([item('owner', true), item('ai', false), item('zone', false)])).toBeNull();
  });

  it('asks the needed items left once the first open is done: the new version brought them', () => {
    const found = newCoreItems([item('owner', true), item('ai', true), item('zone', false), item('voice', false, 'optional')]);
    expect(found?.map((i) => i.id)).toEqual(['zone']);
  });

  it('asks nothing when every needed item is done', () => {
    expect(newCoreItems([item('owner', true), item('ai', true)])).toEqual([]);
  });
});
