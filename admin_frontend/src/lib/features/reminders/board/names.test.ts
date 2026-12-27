import { describe, expect, it } from 'vitest';
import type { Reminder } from '../reminders-model';
import { namedIn, names } from './names';

const r = (person: string, place = '', standing: Reminder['standing'] = 'open') => ({ person, place, standing }) as Reminder;

describe('namedIn', () => {
  it('lists each name once however it is written, in order, with how many open reminders name it', () => {
    const list = [r('Sara', 'Club'), r('sara '), r('Omar'), r('')];
    expect(namedIn(list, 'person').map((n) => [n.key, n.name, n.count])).toEqual([
      ['omar', 'Omar', 1],
      ['sara', 'Sara', 2]
    ]);
    expect(namedIn(list, 'place').map((n) => n.name)).toEqual(['Club']);
  });

  it('leaves out one whose reminders are all closed, unless it is picked', () => {
    const closed = [r('Omar', '', 'done')];
    expect(namedIn(closed, 'person')).toEqual([]);
    expect(namedIn(closed, 'person', 'omar').map((n) => n.count)).toEqual([0]);
  });
});

it('a reminder is kept when it names the one picked, or when none is', () => {
  expect(names(r('Omar '), 'person', 'omar')).toBe(true);
  expect(names(r('Sara'), 'person', 'omar')).toBe(false);
  expect(names(r(''), 'person', '')).toBe(true);
});
