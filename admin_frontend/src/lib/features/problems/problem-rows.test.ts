import { describe, expect, it } from 'vitest';
import type { Problem } from '$lib/api/problems';
import { hrefOf, problemLine, shownFirst, warningLine } from './problem-rows';

const problem = (over: Partial<Problem> = {}): Problem => ({
  id: 'net:1', title: 'Garden camera is down', fix: '', since: null, source: 'Network', tone: 'error', path: '/health', app: 'net', ...over
});

describe('shownFirst', () => {
  const rows = (n: number) => Array.from({ length: n }, (_, i) => problem({ id: String(i) }));
  it('shows five, and never hides a single one', () => {
    expect(shownFirst(rows(6))).toHaveLength(6);
    expect(shownFirst(rows(7))).toHaveLength(5);
  });
});

describe('problemLine', () => {
  it('says who noticed, since when and why, leaving out what is not known', () => {
    const now = new Date(2026, 11, 23, 16, 0).getTime();
    const since = new Date(2026, 11, 23, 13, 7).toISOString();
    expect(problemLine(problem({ since, fix: 'no answer' }), now)).toBe('Network · since Today, 1:07 PM · no answer');
    expect(problemLine(problem())).toBe('Network');
  });
});

describe('warningLine', () => {
  it('says since when, then why, leaving out what is not known', () => {
    const now = new Date(2026, 11, 23, 16, 0).getTime();
    const since = new Date(2026, 11, 23, 13, 7).toISOString();
    expect(warningLine(problem({ since, fix: 'It keeps stopping.' }), now)).toBe('Since Today, 1:07 PM. It keeps stopping.');
    expect(warningLine(problem({ fix: '$4.10 of $5 used today.' }))).toBe('$4.10 of $5 used today.');
    expect(warningLine(problem())).toBe('');
  });
});

describe('hrefOf', () => {
  it("opens the app's own page, or the admin's", () => {
    expect(hrefOf(problem(), [{ extension: 'net', url: 'http://net.hiro.local/' }], '')).toBe('http://net.hiro.local/health');
    expect(hrefOf(problem(), [], '')).toBeUndefined();
    expect(hrefOf(problem({ app: '', path: '/extensions' }), [], '/x')).toBe('/x/extensions');
  });
});
