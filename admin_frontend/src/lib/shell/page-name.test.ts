import { describe, expect, it } from 'vitest';
import { pageName, tabTitle } from '$kit/components/page-name';
import { navItems } from './nav';

// The admin's names for its pages: the top bar and the browser's tab both read them from the menu's list.
describe('pageName', () => {
  it('names every page as the side menu does', () => {
    for (const item of navItems) expect(pageName(item.path)).toBe(item.label);
    expect(pageName('/preferences')).toBe('Settings');
    expect(pageName('/server/one')).toBe('Server & Extensions');
  });

  it('names the pages outside the menu', () => {
    expect(pageName('/welcome')).toBe('Welcome');
    expect(pageName('/sign-in')).toBe('Sign in');
    expect(pageName('/set-up-device')).toBe('Set up this device');
    expect(pageName(null)).toBeNull();
  });

  it("is what the browser's tab says, with the app's name", () => {
    expect(tabTitle(pageName('/memories'))).toBe('Memories - Hiro Core');
    expect(tabTitle(null)).toBe('Hiro Core');
  });
});
