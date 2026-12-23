import { describe, expect, it } from 'vitest';
import { MENU_GROUPS } from './menu';

describe('the side menu', () => {
  it('gives each group two letters of its own, for the menu collapsed to icons', () => {
    const letters = MENU_GROUPS.map((g) => g.short);
    expect(letters).toEqual(['CR', 'CM', 'OP', 'CF']);
    expect(new Set(letters).size).toBe(letters.length);
  });
});
