/**
 * Generic page-level tab preferences (URL `?tab=` + session storage).
 *
 * The address always names the tab that is open, so the side menu's icons (lib/app/menu.ts) link to a tab and mark
 * the one shown: a page passes `followAddress` to `onAddress`, which opens the tab the address names, or
 * names the open one in an address that says none.
 *
 * Replaces the four near-identical `*-preferences.svelte.ts` files in this
 * folder (catalog, server, characters) — they collapse to a
 * one-line `createTabPreferences(...)` call once Phase 2 adoption lands.
 *
 * Graph runs' underline subtab strip with dynamic per-record tabs is
 * intentionally *not* covered by this factory — see
 * `docs/admin-frontend-refactor-plan.md` §2.3. Preferences uses this factory
 * for its page-level `?tab=` strip.
 */
import { goto } from '$app/navigation';
import { page } from '$app/state';
import { untrack } from 'svelte';
import { readSessionString, writeSessionString } from './storage';

export type TabPreferencesOptions<TTab extends string> = {
  /** `PREF_KEYS.<page>ActiveTab`. Persists the last active tab in `sessionStorage`. Left out: a visit that names no
   * tab always opens `defaultTab`. */
  storageKey?: string;
  /** Tab id used when no URL / session value resolves. */
  defaultTab: TTab;
  /** Whitelist used to validate URL/session values; anything else is ignored. */
  allowed: readonly TTab[];
  /**
   * URL query param this strip syncs. Defaults to `'tab'` (page-level tabs).
   * A second-level strip on the same page uses a distinct param (e.g. `'sub'`)
   * so it coexists with the page `?tab=` — `setActiveTab` preserves other params.
   */
  param?: string;
  /**
   * Extra `?param`s owned by this page that should be cleared whenever the
   * tab changes (unless a caller passes a replacement in `extras`). Typical
   * use: tab-scoped filters such as `provider_id`, `model_kind`.
   */
  urlParamsToReset?: readonly string[];
};

export type TabPreferences<TTab extends string> = {
  readonly activeTab: TTab;
  /** Read URL → session → default on page mount. */
  initialize: () => void;
  /**
   * Switch active tab; persists session and replaces history entry.
   *
   * @param tab The next tab id.
   * @param extras Additional `?param=value` pairs to set on the URL after
   *   reset (`urlParamsToReset` is honoured first). Empty values are dropped.
   */
  setActiveTab: (tab: TTab, extras?: Record<string, string>) => Promise<void>;
  /** For `onAddress`: open the tab the address names (a menu icon, a deep link, Back); an address that
   * names none, or one this page doesn't have, gets the open tab's name. */
  followAddress: () => void;
};

/**
 * Run `follow` when a page starts and at each change of the address, for a page's `followAddress`; call it in the page's
 * script, after its tab is restored. Not `afterNavigate`: the shell draws a page once it knows who is asking, after
 * a fresh load's navigation is over.
 */
export function onAddress(follow: () => void): void {
  $effect(() => {
    void page.url.href;
    untrack(follow);
  });
}

export function createTabPreferences<TTab extends string>(
  opts: TabPreferencesOptions<TTab>
): TabPreferences<TTab> {
  const allowedSet = new Set<string>(opts.allowed as readonly string[]);
  const param = opts.param ?? 'tab';

  function normalise(raw: string | null): TTab | null {
    return raw !== null && allowedSet.has(raw) ? (raw as TTab) : null;
  }

  let activeTab = $state<TTab>(opts.defaultTab);

  // The browser's own address: filters and old `#` links write to it without telling SvelteKit's `page`
  const address = () => new URL(typeof window === 'undefined' ? page.url : window.location.href);

  function initialize() {
    activeTab =
      normalise(address().searchParams.get(param)) ??
      normalise(opts.storageKey ? readSessionString(opts.storageKey) : null) ??
      opts.defaultTab;
  }

  function followAddress() {
    const url = address();
    const named = normalise(url.searchParams.get(param));
    if (named !== null) {
      activeTab = named;
      // An old `#` link's tab is in the browser's address alone; the side menu reads it from `page`, so it is told too
      if (page.url.searchParams.get(param) === named) return;
    }
    url.searchParams.set(param, activeTab);
    void goto(`${url.pathname}${url.search}${url.hash}`, { keepFocus: true, noScroll: true, replaceState: true });
  }

  async function setActiveTab(tab: TTab, extras: Record<string, string> = {}) {
    activeTab = tab;
    if (opts.storageKey) writeSessionString(opts.storageKey, tab);

    const nextUrl = new URL(page.url);
    nextUrl.searchParams.set(param, tab);

    if (opts.urlParamsToReset) {
      for (const key of opts.urlParamsToReset) {
        nextUrl.searchParams.delete(key);
      }
    }

    for (const [key, value] of Object.entries(extras)) {
      if (value.trim()) {
        nextUrl.searchParams.set(key, value);
      } else {
        nextUrl.searchParams.delete(key);
      }
    }

    const next = `${nextUrl.pathname}${nextUrl.search}`;
    const current = `${page.url.pathname}${page.url.search}`;
    if (next === current) return;

    await goto(next, {
      keepFocus: true,
      noScroll: true,
      replaceState: true
    });
  }

  return {
    get activeTab() {
      return activeTab;
    },
    initialize,
    setActiveTab,
    followAddress
  };
}
