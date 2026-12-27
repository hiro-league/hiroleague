import { describe, expect, it } from 'vitest';
import type { ReminderTimeState } from '$lib/api/reminders';
import { blankRepeat, type Reminder, type Repeat } from '../reminders-model';
import { byDay, scoreOf, streakOf, timesOf, daysAround, dayTitle, laterOn, leftFirst, type ReminderTime } from './times';

const at = (d: number, h: number, m = 0, s = 0) => new Date(2026, 5, d, h, m, s).getTime(); // June 2026
const NOW = at(12, 20);

const reminder = (over: Partial<Reminder> = {}): Reminder =>
  ({ id: '7', title: 'Water the plants', repeat: null, standing: 'open', times: [], ...over }) as Reminder;

const time = (at: number, state: ReminderTimeState) => ({ at, allDay: false, state });
/** Done on Wednesday, not said on Thursday and Friday, coming on Saturday. */
const daily = () =>
  reminder({
    repeat: { ...blankRepeat(), unit: 'days' },
    times: [time(at(10, 9), 'done'), time(at(11, 9), 'unmarked'), time(at(12, 9), 'unmarked'), time(at(13, 9), 'coming')]
  });

it('gives each time its reminder and a key of its own', () => {
  const times = timesOf(daily());
  expect(times.map((t) => [new Date(t.at).getDate(), t.state, t.reminder.id])).toEqual([
    [10, 'done', '7'],
    [11, 'unmarked', '7'],
    [12, 'unmarked', '7'],
    [13, 'coming', '7']
  ]);
  expect(new Set(times.map((t) => t.key)).size).toBe(4);
});

describe('laterOn', () => {
  const next = (repeat: Partial<Repeat>) => timesOf(reminder({ repeat: { ...blankRepeat(), ...repeat }, times: [time(at(13, 9), 'coming')] }))[0]; // Sat, Jun 13, 9 AM
  const days = (repeat: Partial<Repeat>) =>
    Array.from({ length: 17 }, (_, i) => 12 + i).filter((d) => laterOn(next(repeat), `2026-06-${d}`));

  it('falls on each day after the next one, by its rhythm', () => {
    expect(laterOn(next({ unit: 'days' }), '2026-06-14')).toMatchObject({ at: at(14, 9), state: 'coming' });
    expect(days({ unit: 'days', every: 5 })).toEqual([18, 23, 28]);
    expect(days({ unit: 'weeks' })).toEqual([20, 27]);
    expect(days({ unit: 'weeks', weekdays: [1, 6] })).toEqual([15, 20, 22, 27]);
    expect(days({ unit: 'weeks', every: 2, weekdays: [1, 6] })).toEqual([22, 27]);
  });

  it('leaves out a skipped day and what is past the end', () => {
    expect(days({ unit: 'days', every: 5, skip: '2026-06-18', ends: 'date', endDate: '2026-06-24' })).toEqual([23]);
  });

  it('says nothing for a rhythm its next time does not settle', () => {
    expect(days({ unit: 'days', from: 'done' })).toEqual([]);
    expect(days({ unit: 'days', ends: 'count', endCount: 3 })).toEqual([]);
    expect(days({ rhythm: 'timesAWeek' })).toEqual([]);
  });
});

describe('the counts', () => {
  it('scores what was done out of all', () => {
    expect(scoreOf(timesOf(daily()))).toEqual({ done: 1, total: 4 });
  });

  it('counts a run up to the last time that passed, and waits for today', () => {
    const run = (...s: ReminderTimeState[]) => s.map((state, i) => ({ at: at(12 - s.length + 1 + i, 9), state }) as ReminderTime);
    expect(streakOf(run('unmarked', 'done', 'done'), '2026-06-12')).toBe(2);
    expect(streakOf(run('done', 'done', 'unmarked'), '2026-06-12')).toBe(2);
    expect(streakOf(run('done', 'missed', 'done'), '2026-06-12')).toBe(1);
    expect(streakOf(run('done', 'unmarked', 'unmarked'), '2026-06-12')).toBe(0);
  });
});

describe('days', () => {
  it('puts a day in the middle of its seven', () => {
    const days = daysAround('2026-06-29');
    expect(days).toEqual(['2026-06-26', '2026-06-27', '2026-06-28', '2026-06-29', '2026-06-30', '2026-07-01', '2026-07-02']);
  });

  it('gives a day its title', () => {
    expect(dayTitle('2026-06-12', NOW)).toEqual({ name: 'Friday', date: 'June 12' });
    expect(dayTitle('2026-06-09', NOW)).toEqual({ name: 'Tuesday', date: 'June 9' });
    expect(dayTitle('2027-01-02', NOW)).toEqual({ name: 'Saturday', date: 'January 2, 2027' });
  });

  it('keeps what is left to do above what is done', () => {
    const t = (h: number, state: ReminderTimeState) => ({ at: at(12, h), state }) as ReminderTime;
    const list = leftFirst([t(8, 'done'), t(9, 'unmarked'), t(10, 'missed'), t(20, 'coming')]);
    expect(list.map((x) => new Date(x.at).getHours())).toEqual([9, 20, 8, 10]);
  });

  it('puts times under their day', () => {
    expect(byDay(timesOf(daily())).map((d) => [d.ymd, d.times.length])).toEqual([
      ['2026-06-10', 1],
      ['2026-06-11', 1],
      ['2026-06-12', 1],
      ['2026-06-13', 1]
    ]);
  });
});
