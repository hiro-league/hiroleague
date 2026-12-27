import { describe, expect, it } from 'vitest';
import type { ReminderData, ReminderRepeatData } from '$lib/api/reminders';
import { fieldsOf, reminderOf, repeatOf } from './reminders-data';

function repeat(more: Partial<ReminderRepeatData> = {}): ReminderRepeatData {
  return {
    every: 1,
    unit: 'week',
    weekdays: [],
    month_day: null,
    month_weekday: '',
    times_per_week: null,
    counted_from: 'date',
    starts: '',
    ends_on: '',
    ends_after: null,
    skip: [],
    ...more
  };
}

function data(more: Partial<ReminderData> = {}): ReminderData {
  return {
    id: 12,
    title: 'Dentist',
    emoji: '🦷',
    prompt: 'Dentist on Tuesday at 3 PM.',
    about_person: '',
    place: '',
    date: '2026-12-08',
    time: '15:00',
    part_of_day: '',
    deadline: '',
    early_alerts: [],
    repeat: null,
    importance: 'medium',
    asked_by: 'person',
    follow_up: true,
    next_look: '2026-12-07T06:00:00Z',
    stays_worth: 90,
    aspects: { how_early: 'A day before', done: 'Done once it is paid', time_does: 'A late fee after the 25th', importance: 'Strong: a late fee', asked: 'Asked for it' },
    status: 'open',
    words_behind: false,
    created_at: '2026-12-05T10:00:00Z',
    updated_at: '2026-12-05T10:00:00Z',
    closed_at: '',
    history: [{ at: '2026-12-05T10:00:00Z', text: 'Kept by Hiro, from your conversation' }],
    times: [{ at: '2026-12-08T13:00:00Z', all_day: false, state: 'coming' }],
    ...more
  };
}

describe('reminderOf', () => {
  it('reads the core reminder as the page shows it', () => {
    const r = reminderOf(data({ early_alerts: [1440, 60], importance: 'strong' }));
    expect(r).toMatchObject({ id: '12', words: 'Dentist on Tuesday at 3 PM.', early: ['1d', '1h'], weight: 'strong', keptBy: 'you' });
    expect(r.nextLook).toBe(Date.parse('2026-12-07T06:00:00Z'));
    expect(r.record).toEqual([{ at: Date.parse('2026-12-05T10:00:00Z'), text: 'Kept by Hiro, from your conversation' }]);
    expect(r.emoji).toBe('🦷');
    expect(r.times).toEqual([{ at: Date.parse('2026-12-08T13:00:00Z'), allDay: false, state: 'coming' }]);
    expect(reminderOf(data({ next_look: '' })).nextLook).toBeNull();
  });

  it('reads each kind of repeat', () => {
    expect(repeatOf(repeat({ weekdays: ['sun', 'thu'] }), '')).toMatchObject({ rhythm: 'every', unit: 'weeks', weekdays: [0, 4] });
    expect(repeatOf(repeat({ unit: 'month', month_day: -1 }), '')).toMatchObject({ unit: 'months', monthOn: 'last' });
    expect(repeatOf(repeat({ unit: 'month', month_weekday: '1 fri' }), '')).toMatchObject({ monthOn: 'weekday', nth: 1, nthWeekday: 5 });
    // A month's day left to the date reads as the date's day
    expect(repeatOf(repeat({ unit: 'month' }), '2026-12-08')).toMatchObject({ monthOn: 'day', monthDay: 8 });
    expect(repeatOf(repeat({ times_per_week: 3 }), '')).toMatchObject({ rhythm: 'timesAWeek', timesAWeek: 3 });
    expect(repeatOf(repeat({ ends_after: 5, counted_from: 'done' }), '')).toMatchObject({ ends: 'count', endCount: 5, from: 'done' });
    expect(repeatOf(repeat({ ends_on: '2027-01-31', skip: ['2026-12-25'] }), '')).toMatchObject({ ends: 'date', endDate: '2027-01-31', skip: '2026-12-25' });
  });
});

describe('fieldsOf', () => {
  it('sends back unchanged what the page left alone, exactly as it came', () => {
    const before = data({ early_alerts: [90, 60], repeat: repeat({ unit: 'month', starts: '2026-12-01', skip: ['2026-12-25', '2027-01-25'] }) });
    const fields = fieldsOf({ ...reminderOf(before), title: 'Dentist, Dr. Lee' }, before);
    expect(fields.title).toBe('Dentist, Dr. Lee');
    expect(fields.emoji).toBe('🦷');
    expect(fields.early_alerts).toEqual([90, 60]);
    expect(fields.repeat).toEqual(before.repeat);
    expect(fields.next_look).toBe('2026-12-07T06:00:00Z');
    expect(fields.stays_worth).toBe(90);
    expect(fields.aspects).toEqual(before.aspects);
  });

  it('writes a changed repeat and early alerts, keeping what the page has no choice for', () => {
    const before = data({ early_alerts: [90], repeat: repeat({ starts: '2026-12-01', skip: ['2026-12-25', '2027-01-25'] }) });
    const shown = reminderOf(before);
    const edited = { ...shown, early: ['1d' as const], repeat: { ...shown.repeat!, unit: 'months' as const, monthOn: 'weekday' as const, nth: -1, nthWeekday: 1, skip: '2027-02-22' } };
    const fields = fieldsOf(edited, before);
    expect(fields.early_alerts).toEqual([90, 1440]);
    expect(fields.repeat).toEqual(
      repeat({ unit: 'month', month_weekday: '-1 mon', starts: '2026-12-01', skip: ['2027-02-22', '2027-01-25'] })
    );
  });

  it('sends a count in a week as a weekly repeat, and no next look when Hiro no longer follows up', () => {
    const before = data({ repeat: repeat() });
    const shown = reminderOf(before);
    const fields = fieldsOf({ ...shown, followsUp: false, repeat: { ...shown.repeat!, rhythm: 'timesAWeek', timesAWeek: 2 } }, before);
    expect(fields.repeat).toMatchObject({ unit: 'week', every: 1, times_per_week: 2, weekdays: [] });
    expect(fields).toMatchObject({ follow_up: false, next_look: '' });
  });
});
