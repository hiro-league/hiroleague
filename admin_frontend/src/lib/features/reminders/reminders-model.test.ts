import { describe, expect, it } from 'vitest';
import {
  aspectRows,
  spanText,
  blankRepeat,
  earlyText,
  listText,
  nthDay,
  repeatText,
  whenText,
  type Reminder
} from './reminders-model';

/** Thursday, December 3, 2026, noon. */
const NOW = new Date(2026, 11, 3, 12).getTime();

function reminder(id: string, more: Partial<Reminder> = {}): Reminder {
  return {
    id,
    title: id,
    emoji: '',
    words: `${id}, in words.`,
    person: '',
    place: '',
    date: '',
    time: '',
    dayPart: '',
    deadline: '',
    early: [],
    repeat: null,
    weight: 'medium',
    standing: 'open',
    record: [],
    times: [],
    keptBy: 'you',
    followsUp: true,
    nextLook: null,
    wordsBehind: false,
    aspects: { howEarly: '', done: '', timeDoes: '', importance: '', asked: '' },
    staysWorth: 0,
    ...more
  };
}

describe('how a setting reads', () => {
  it('says the day with its time or its part of the day', () => {
    expect(whenText(reminder('a', { date: '2026-12-04', time: '15:00' }), NOW)).toBe('Tomorrow, 3:00 PM');
    expect(whenText(reminder('b', { date: '2026-12-03', dayPart: 'evening' }), NOW)).toBe('Today, in the evening');
    expect(whenText(reminder('c', { deadline: '2026-12-08' }), NOW)).toBe('');
  });

  it('lists early alerts furthest first', () => {
    expect(earlyText(['1h', '1d'])).toBe('The day before, and an hour before');
    expect(earlyText(['1w'])).toBe('A week before');
  });

  it('says a repeat in words', () => {
    expect(repeatText({ ...blankRepeat(), weekdays: [4, 1] }, NOW)).toBe('Every week on Mon and Thu');
    expect(repeatText({ ...blankRepeat(), every: 3, unit: 'months', monthDay: 12, from: 'done' }, NOW)).toBe(
      'Every 3 months on the 12th, counted from when you did it'
    );
    expect(repeatText({ ...blankRepeat(), unit: 'months', monthOn: 'weekday', nth: 1, nthWeekday: 5 }, NOW)).toBe(
      'Every month on the first Friday'
    );
    expect(repeatText({ ...blankRepeat(), unit: 'months', monthOn: 'last' }, NOW)).toBe('Every month on the last day');
    expect(repeatText({ ...blankRepeat(), rhythm: 'timesAWeek', timesAWeek: 3, ends: 'count', endCount: 21 }, NOW)).toBe(
      '3 times a week, 21 times in all'
    );
    expect(repeatText({ ...blankRepeat(), unit: 'days', ends: 'date', endDate: '2026-12-10' }, NOW)).toBe(
      'Every day, until Thu, Dec 10'
    );
  });

  it('writes lists and days of the month', () => {
    expect(listText(['Mon', 'Wed', 'Fri'])).toBe('Mon, Wed and Fri');
    expect(nthDay(1)).toBe('1st');
    expect(nthDay(12)).toBe('12th');
    expect(nthDay(23)).toBe('23rd');
  });
});

describe('aspectRows', () => {
  it("shows each aspect in the agent's words beside the setting that follows from it", () => {
    const r = reminder('1', {
      early: ['1d'],
      weight: 'strong',
      staysWorth: 1800,
      aspects: { howEarly: 'A day before', done: 'Done once paid', timeDoes: 'A late fee after the 25th', importance: 'Strong: a fee', asked: 'Asked for it' }
    });
    const rows = aspectRows(r);
    expect(rows.map((x) => x.label)).toEqual(['How early it is worth raising', 'What done looks like', 'What time does to it', 'Importance', 'Asked for']);
    expect(rows[0]).toMatchObject({ words: 'A day before', setting: 'Early alerts: The day before' });
    expect(rows[2].setting).toBe('Worth saying until 1 day 6 hours after its time');
    expect(rows[3].setting).toBe('Importance: Strong');
    expect(aspectRows(reminder('2', { keptBy: 'hiro' }))[4].setting).toBe("Added by: Hiro's idea");
  });

  it('says spans in words', () => {
    expect(spanText(15)).toBe('15 minutes');
    expect(spanText(60)).toBe('1 hour');
    expect(spanText(1530)).toBe('1 day 1 hour 30 minutes');
  });
});
