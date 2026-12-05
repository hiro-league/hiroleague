import { describe, expect, it } from 'vitest';
import { filterEvents, partCounts, touches } from './events-model';
import { mockEvents } from './mock-events';

/** Thursday, December 3, 2026, noon: the mock day is the day before. */
const NOW = new Date(2026, 11, 3, 12).getTime();
const { events, wakeups, rounds } = mockEvents(NOW);
const ids = (f: Partial<Parameters<typeof filterEvents>[1]>) =>
  filterEvents(events, { kinds: [], verdicts: [], part: null, query: '', ...f }).map((e) => e.id);

describe('filterEvents', () => {
  it('keeps every event, newest first, with no filter', () => {
    const all = ids({});
    expect(all).toHaveLength(events.length);
    expect(all[0]).toBe('e9');
  });

  it('keeps the picked kinds and verdicts', () => {
    expect(ids({ kinds: ['message'] })).toEqual(['e8', 'e4', 'e2']);
    expect(ids({ verdicts: ['held', 'dropped'] })).toEqual(['e9', 'e6']);
  });

  it('keeps the events a part worked on, and the words', () => {
    expect(ids({ part: 'turn' })).toEqual(['e8', 'e4', 'e2']);
    expect(ids({ query: 'quiet' })).toEqual(['e9']);
  });
});

describe('partCounts', () => {
  it('says what each part did that day', () => {
    const counts = partCounts(events, wakeups, rounds);
    expect(counts.hub).toBe('9 events');
    expect(counts.gate).toBe('7 passed · 1 held · 1 dropped');
    expect(counts.turn).toBe('3 replies');
    expect(counts.scheduler).toBe('7 wake-ups · 3 waiting');
  });

  it('counts a part only for the events it worked on', () => {
    const dropped = events.find((e) => e.id === 'e6')!;
    expect(touches(dropped, 'gate')).toBe(true);
    expect(touches(dropped, 'delivery')).toBe(false);
  });
});
