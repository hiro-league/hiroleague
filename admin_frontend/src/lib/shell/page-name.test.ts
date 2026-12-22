import { describe, expect, it } from 'vitest';
import { pageName } from './page-name';

describe('pageName', () => {
  it('names a page as the side menu does', () => {
    expect(pageName('/')).toBe('Dashboard');
    expect(pageName('/events')).toBe('Conversation journeys');
    expect(pageName('/preferences')).toBe('Settings');
  });

  it("gives the app's name where no page of the menu is open", () => {
    expect(pageName(null)).toBe('Hiro Core');
    expect(pageName('/sign-in')).toBe('Hiro Core');
  });
});
