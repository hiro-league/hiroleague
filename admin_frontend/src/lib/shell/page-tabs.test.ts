import { afterEach, describe, expect, it } from 'vitest';
import { firstLeaf, menuFor, pageTabs, tabShown, type MenuPage } from '$kit/components/menu';
import type { Access, Me } from '$lib/app/api';
import { CORE_FEATURES } from './core-access';
import { setFeaturesOff } from './feature-switches.svelte';
import { navItems, tabIds } from './nav';
import { shownTabs, shownTabWords } from './page-tabs';

const me = (access: Record<string, Access>, owner = false) => ({ owner, state: 'ok', access }) as unknown as Me;
const everything = Object.fromEntries(CORE_FEATURES.map((f) => [f, 'use' as const]));
const owner = me({ ...everything, initiation: 'use' }, true);

const rows = (who: Me) => menuFor(who).flatMap((g) => g.pages);
const row = (who: Me, path: string): MenuPage | undefined => rows(who).find((p) => p.route === path);
const icons = (who: Me, path: string) => row(who, path)?.tabs?.map((t) => t.value);
const ids = (who: Me, path: string) => shownTabs(who, path).map((t) => t.id);

afterEach(() => setFeaturesOff([]));

describe('the menu and the page show the same tabs', () => {
  it('on every page, for the owner', () => {
    for (const item of navItems.filter((i) => i.tabs && row(owner, i.path))) expect(icons(owner, item.path), item.path).toEqual(ids(owner, item.path));
  });

  it('only the tabs whose core feature the person has', () => {
    const logsOnly = me({ logs: 'see', 'logs.runs': 'no' });
    expect(icons(logsOnly, '/logs')).toEqual(['logs', 'stories']);
    expect(ids(logsOnly, '/logs')).toEqual(['logs', 'stories']);
    const profiles = me({ 'ai.profiles': 'see' });
    expect(icons(profiles, '/catalog')).toEqual(['profiles']);
    expect(ids(profiles, '/catalog')).toEqual(['profiles']);
  });

  it('keeps every tab on the page when none is open (the page itself is refused)', () => {
    expect(ids(me({}), '/logs')).toEqual(['logs', 'stories', 'runs', 'usage']);
    expect(shownTabs(null, '/logs')).toHaveLength(4);
  });

  it("drops a switched off feature's tabs from both", () => {
    expect(icons(owner, '/events')).toEqual(['events', 'held', 'looks', 'wakes', 'runs']);
    setFeaturesOff(['initiation', 'reminders']);
    expect(icons(owner, '/events')).toEqual(['events', 'held']);
    expect(ids(owner, '/events')).toEqual(['events', 'held']);
  });

  it('leaves out the tabs of a feature this build does not have', () => {
    expect(ids(owner, '/server')).toEqual(['workspaces', 'setup']);
    expect(tabIds('/server')).toEqual(['workspaces', 'setup']);
    expect(ids(owner, '/preferences')).toEqual(['models', 'agent', 'graph-engine', 'reminders']);
  });
});

describe('what a menu link opens', () => {
  it("is a tab the address can name, and a page's first link its first tab", () => {
    for (const item of navItems.filter((i) => i.tabs)) {
      const tabs = pageTabs(owner, item.path);
      for (const t of tabs) expect(tabIds(item.path), item.path).toContain(firstLeaf(t));
      expect(firstLeaf(tabs[0]), item.path).toBe(tabIds(item.path)[0]);
    }
  });

  it('marks the tab holding the sub-tab shown', () => {
    const catalog = row(owner, '/catalog')!;
    expect(tabShown(catalog, 'voices', null)).toBe('profiles');
    expect(tabShown(catalog, 'models', null)).toBe('models');
    expect(tabShown(catalog, null, null)).toBe('providers');
  });
});

it('gives the names alone to a page that shows its tabs in words', () => {
  expect(shownTabWords(owner, '/extensions')).toEqual([
    { id: 'all', label: 'All' },
    { id: 'approval', label: 'Needs approval' }
  ]);
});
