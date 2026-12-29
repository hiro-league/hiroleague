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
    for (const item of navItems.filter((i) => tabIds(i.path).length > 1 && row(owner, i.path))) expect(icons(owner, item.path), item.path).toEqual(ids(owner, item.path));
  });

  it('only the tabs whose core feature the person has', () => {
    const logsOnly = me({ logs: 'see', 'logs.runs': 'no' });
    expect(icons(logsOnly, '/logs')).toEqual(['logs', 'stories']);
    expect(ids(logsOnly, '/logs')).toEqual(['logs', 'stories']);
    const profiles = me({ 'ai.profiles': 'see' });
    expect(icons(profiles, '/catalog')).toEqual(['profiles']);
    expect(ids(profiles, '/catalog')).toEqual(['profiles']);
  });

  it('gives Server & Extensions to someone with either feature, with that tab alone', () => {
    for (const [feature, tab] of [['server', 'workspaces'], ['extensions', 'extensions']]) {
      const one = me({ [feature]: 'see' });
      expect(icons(one, '/server')).toEqual([tab]);
      expect(ids(one, '/server')).toEqual([tab]);
    }
    expect(row(me({ logs: 'see' }), '/server')).toBeUndefined();
  });

  it("gives Settings to someone with either right: Hiro's tab for both, the others for the settings", () => {
    const character = me({ 'assistant.characters': 'see' });
    expect(icons(character, '/preferences')).toEqual(['hiro']);
    expect(ids(character, '/preferences')).toEqual(['hiro']);
    expect(ids(me({ settings: 'see' }), '/preferences')).toEqual(['models', 'agent', 'graph-engine', 'hiro', 'features', 'skills-tools']);
    expect(row(me({ logs: 'see' }), '/preferences')).toBeUndefined();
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

  it('shows no tab where this build leaves the page only one: Chats is its messages', () => {
    expect(tabIds('/chats')).toEqual(['messages']);
    expect(row(owner, '/chats')?.title).toBe('Chats');
    expect(icons(owner, '/chats')).toBeUndefined();
    expect(ids(owner, '/chats')).toEqual([]);
  });

  it('leaves out the tabs of a feature this build does not have', () => {
    expect(ids(owner, '/server')).toEqual(['workspaces', 'extensions']);
    expect(tabIds('/server')).toEqual(['workspaces', 'extensions']);
    expect(ids(owner, '/preferences')).toEqual(['models', 'agent', 'graph-engine', 'hiro', 'features', 'skills-tools']);
    expect(row(owner, '/characters')).toBeUndefined();
  });
});

describe('what a menu link opens', () => {
  it("is a tab the address can name, and a page's first link its first tab", () => {
    for (const item of navItems.filter((i) => tabIds(i.path).length > 1)) {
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
  expect(shownTabWords(owner, '/server')).toEqual([
    { id: 'workspaces', label: 'Server' },
    { id: 'extensions', label: 'Extensions' }
  ]);
});
