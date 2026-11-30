import { describe, expect, it } from 'vitest';
import type { SetupItem } from '$lib/api/setup';
import { newItems, upgradeSteps } from './app-upgrade';

const ids = (has: Parameters<typeof upgradeSteps>[0]) => upgradeSteps(has).map((s) => s.id);

describe('upgradeSteps', () => {
  it('shows every step when the new version brings notes, asks and settings', () => {
    expect(ids({ notes: true, asks: true, settings: true })).toEqual(['new', 'upgrade', 'approve', 'settings']);
  });

  it('keeps only the upgrade when nothing else is new', () => {
    expect(ids({ notes: false, asks: false, settings: false })).toEqual(['upgrade']);
  });

  it('skips the asks when the new version asks for nothing more', () => {
    expect(ids({ notes: true, asks: false, settings: true })).toEqual(['new', 'upgrade', 'settings']);
  });
});

describe('newItems', () => {
  const item = (id: string, level: 'needed' | 'optional', done: boolean): SetupItem => ({
    id, level, done, title: id, group: '', fields: [], link: { app: null, path: '' }, next: null
  });

  it('keeps the needed items not done: the new version brought them', () => {
    const items = [item('repo', 'needed', true), item('nightly', 'needed', false), item('review-ai', 'optional', false)];
    expect([...newItems(items)]).toEqual(['nightly']);
  });
});
