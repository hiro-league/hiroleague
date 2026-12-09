import { describe, expect, it } from 'vitest';
import { daysIn, midnight, spanLabel } from './day-span';

describe('day spans', () => {
  const now = new Date(2026, 11, 10, 15).getTime();
  const span = (first: [number, number, number], days: number) => {
    const from = new Date(...first).getTime();
    return { from, to: midnight(from, days) };
  };

  it('names one day by its day, and more by their first and last', () => {
    expect(spanLabel(span([2026, 11, 10], 1), now)).toBe('Today');
    expect(spanLabel(span([2026, 11, 7], 1), now)).toBe('Mon, Dec 7');
    expect(spanLabel(span([2026, 11, 4], 7), now)).toBe('Dec 4 – Dec 10');
    expect(spanLabel(span([2025, 11, 29], 7), now)).toBe('Dec 29, 2025 – Jan 4');
  });

  it('counts whole days, a day of 23 or 25 hours included', () => {
    expect(daysIn(span([2026, 2, 1], 31))).toBe(31);
    expect(daysIn(span([2026, 9, 20], 14))).toBe(14);
  });
});
