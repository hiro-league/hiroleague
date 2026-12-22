// A page's tabs for the page itself, from the one list the side menu reads too (nav.ts, through lib/app/menu.ts): a tab
// this person may not open, or whose feature is off, is in neither. Pure, with tests (page-tabs.test.ts).
import type { Component } from 'svelte';
import type { Me } from '$lib/app/api';
import { MENU_PAGES } from '$lib/app/menu';
import { pageTabs, type MenuTab } from '$kit/components/menu';

export type ShownTab<T extends string> = { id: T; label: string; icon: Component };

const shownTab = <T extends string>(t: MenuTab): ShownTab<T> => ({ id: t.value as T, label: t.title, icon: t.icon });

/** The tabs this person gets on a page. With none of them, every tab (the page itself is refused before it draws, or who
 * is asking isn't known and each tab says why it can't load). */
export function shownTabs<T extends string>(me: Me | null, path: string): ShownTab<T>[] {
  const mine = pageTabs(me, path);
  return (mine.length ? mine : (MENU_PAGES[path]?.tabs ?? [])).map((t) => shownTab<T>(t));
}

/** The same without the icons, for a page that shows its tabs in words alone. */
export const shownTabWords = <T extends string>(me: Me | null, path: string): Omit<ShownTab<T>, 'icon'>[] =>
  shownTabs<T>(me, path).map(({ id, label }) => ({ id, label }));
