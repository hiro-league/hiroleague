import { describe, it, expect, beforeEach, vi } from 'vitest';

// Session storage no-ops with browser off, isolating the URL-param logic under test.
vi.mock('$app/environment', () => ({ browser: false }));

// Mutable URL + a goto stub that applies the navigation (mirrors SvelteKit replacing the URL).
const nav = vi.hoisted(() => ({
  url: new URL('http://localhost/p'),
  goto: vi.fn(async (href: string) => {
    nav.url = new URL(href, 'http://localhost');
  })
}));
vi.mock('$app/navigation', () => ({ goto: (...a: unknown[]) => nav.goto(...(a as [string])) }));
vi.mock('$app/state', () => ({
  get page() {
    return { url: nav.url };
  }
}));

import { createTabPreferences } from './create-tab-preferences.svelte';

beforeEach(() => {
  nav.url = new URL('http://localhost/p');
  vi.clearAllMocks();
});

describe('createTabPreferences — param defaults to "tab"', () => {
  it('initialize reads ?tab=', () => {
    nav.url = new URL('http://localhost/p?tab=models&extra=keep');
    const prefs = createTabPreferences({
      storageKey: 'k',
      defaultTab: 'overview',
      allowed: ['overview', 'models']
    });
    prefs.initialize();
    expect(prefs.activeTab).toBe('models');
  });

  it('setActiveTab serialises ?tab=', async () => {
    nav.url = new URL('http://localhost/p');
    const prefs = createTabPreferences({
      storageKey: 'k',
      defaultTab: 'a',
      allowed: ['a', 'b']
    });
    await prefs.setActiveTab('b');
    expect(nav.goto).toHaveBeenCalledTimes(1);
    expect(nav.url.searchParams.get('tab')).toBe('b');
  });
});

describe('createTabPreferences — custom param ("sub")', () => {
  it('initialize reads ?sub= and ignores the page-level ?tab=', () => {
    nav.url = new URL('http://localhost/p?tab=knowledge&sub=report');
    const prefs = createTabPreferences({
      storageKey: 'k',
      defaultTab: 'execute',
      allowed: ['execute', 'report'],
      param: 'sub'
    });
    prefs.initialize();
    expect(prefs.activeTab).toBe('report');
  });

  it('setActiveTab writes ?sub= and preserves the page-level ?tab=', async () => {
    nav.url = new URL('http://localhost/p?tab=knowledge');
    const prefs = createTabPreferences({
      storageKey: 'k',
      defaultTab: 'execute',
      allowed: ['execute', 'answers'],
      param: 'sub'
    });
    await prefs.setActiveTab('answers');
    expect(nav.url.searchParams.get('sub')).toBe('answers');
    expect(nav.url.searchParams.get('tab')).toBe('knowledge');
  });

  it('followAddress picks up the custom param after navigation', () => {
    const prefs = createTabPreferences({
      storageKey: 'k',
      defaultTab: 'execute',
      allowed: ['execute', 'corpus'],
      param: 'sub'
    });
    prefs.initialize();
    expect(prefs.activeTab).toBe('execute');
    nav.url = new URL('http://localhost/p?sub=corpus');
    prefs.followAddress();
    expect(prefs.activeTab).toBe('corpus');
    expect(nav.goto).not.toHaveBeenCalled();
  });
});

describe('createTabPreferences — the address always names the open tab', () => {
  const make = () => createTabPreferences({ defaultTab: 'a', allowed: ['a', 'b'] });

  it('names the open tab in an address that says none, keeping the rest of it', () => {
    nav.url = new URL('http://localhost/p?story=7#here');
    const prefs = make();
    prefs.initialize();
    prefs.followAddress();
    expect(nav.goto).toHaveBeenCalledWith('/p?story=7&tab=a#here', expect.objectContaining({ replaceState: true }));
  });

  it('keeps the tab that is open when a link to the same page names none', async () => {
    const prefs = make();
    await prefs.setActiveTab('b');
    nav.url = new URL('http://localhost/p');
    prefs.followAddress();
    expect(prefs.activeTab).toBe('b');
    expect(nav.url.searchParams.get('tab')).toBe('b');
  });

  it('puts the open tab in place of one the page does not have', () => {
    nav.url = new URL('http://localhost/p?tab=gone');
    const prefs = make();
    prefs.initialize();
    prefs.followAddress();
    expect(nav.url.searchParams.get('tab')).toBe('a');
  });

  it('tells SvelteKit of a tab only the browser address has (an old # link), once', () => {
    nav.url = new URL('http://localhost/p#old-b');
    vi.stubGlobal('window', { location: { href: 'http://localhost/p?tab=b' } });
    try {
      const prefs = make();
      prefs.initialize();
      prefs.followAddress();
      expect(prefs.activeTab).toBe('b');
      expect(nav.url.searchParams.get('tab')).toBe('b');
      prefs.followAddress();
      expect(nav.goto).toHaveBeenCalledTimes(1);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('names the default tab too when it is picked', async () => {
    nav.url = new URL('http://localhost/p?tab=b');
    const prefs = make();
    prefs.initialize();
    await prefs.setActiveTab('a');
    expect(nav.url.searchParams.get('tab')).toBe('a');
  });
});
