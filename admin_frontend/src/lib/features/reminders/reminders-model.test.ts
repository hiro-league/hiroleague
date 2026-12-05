import { describe, expect, it } from 'vitest';
import {
  blankRepeat,
  earlyText,
  filterReminders,
  sortSections,
  lineDate,
  listText,
  nthDay,
  organise,
  repeatText,
  saved,
  whenText,
  type Reminder
} from './reminders-model';

/** Thursday, December 3, 2026, noon. */
const NOW = new Date(2026, 11, 3, 12).getTime();

function reminder(id: string, more: Partial<Reminder> = {}): Reminder {
  return {
    id,
    title: id,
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
    keptBy: 'you',
    followsUp: true,
    nextLook: null,
    wordsBehind: false,
    ...more
  };
}

describe('organise', () => {
  it('groups by day the way Things does, and leaves out empty groups', () => {
    const sections = organise(
      [
        reminder('later', { date: '2026-12-09' }),
        reminder('overdue', { date: '2026-12-01' }),
        reminder('tonight', { date: '2026-12-03', time: '18:30' }),
        reminder('morning', { date: '2026-12-03', dayPart: 'morning' }),
        reminder('soon', { deadline: '2026-12-05' }),
        reminder('karim', { person: 'Karim' }),
        reminder('done', { standing: 'done', record: [{ at: NOW - 1000, text: 'Closed.' }] })
      ],
      NOW
    );
    expect(sections.map((s) => s.key)).toEqual(['today', 'upcoming', 'nodate', 'closed']);
    expect(sections[0].reminders.map((r) => r.id)).toEqual(['overdue', 'tonight', 'morning']);
    expect(sections[1].reminders.map((r) => r.id)).toEqual(['soon', 'later']);
    expect(sections[2].reminders.map((r) => r.id)).toEqual(['karim']);
  });

  it('keeps paused reminders apart, and the latest closed first', () => {
    const sections = organise(
      [
        reminder('piano', { date: '2026-12-05', standing: 'paused' }),
        reminder('old', { standing: 'dropped', record: [{ at: NOW - 9000, text: 'Dropped.' }] }),
        reminder('new', { standing: 'done', record: [{ at: NOW - 10, text: 'Done.' }] })
      ],
      NOW
    );
    expect(sections.map((s) => s.key)).toEqual(['paused', 'closed']);
    expect(sections[1].reminders.map((r) => r.id)).toEqual(['new', 'old']);
  });
});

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

  it('shows at the line Today, Tomorrow, then the date, and "Before" for a deadline alone', () => {
    expect(lineDate(reminder('a', { date: '2026-12-03', time: '18:30' }), 'today', NOW)).toBe('Today, 6:30 PM');
    expect(lineDate(reminder('b', { date: '2026-12-04' }), 'upcoming', NOW)).toBe('Tomorrow');
    expect(lineDate(reminder('c', { date: '2026-12-09' }), 'upcoming', NOW)).toBe('Wed, Dec 9');
    expect(lineDate(reminder('d', { deadline: '2026-12-04' }), 'upcoming', NOW)).toBe('Before tomorrow');
    expect(lineDate(reminder('e', { deadline: '2026-12-08' }), 'upcoming', NOW)).toBe('Before Tue, Dec 8');
  });
});

describe('saved', () => {
  it('marks the words behind when a setting changes, and clears it when the words change', () => {
    const before = reminder('a', { date: '2026-12-04' });
    const moved = saved(before, { ...before, date: '2026-12-05' }, NOW);
    expect(moved.wordsBehind).toBe(true);
    const rewritten = saved(moved, { ...moved, words: 'New words.' }, NOW);
    expect(rewritten.wordsBehind).toBe(false);
  });

  it('puts a change of where it stands on the record', () => {
    const before = reminder('a');
    const done = saved(before, { ...before, standing: 'done' }, NOW);
    expect(done.record).toEqual([{ at: NOW, text: 'Marked done on this page' }]);
    expect(saved(done, { ...done, standing: 'open' }, NOW).record.at(-1)?.text).toBe('Reopened on this page');
  });

  it('drops the next look when Hiro no longer follows up', () => {
    const before = reminder('a', { nextLook: NOW + 1000 });
    expect(saved(before, { ...before, followsUp: false }, NOW).nextLook).toBeNull();
  });
});

describe('filters and sorting', () => {
  // Thursday, Dec 3: this week ends on Sunday, Dec 6, and this month on Thursday, Dec 31.
  const list = [
    reminder('overdue', { date: '2026-12-01', weight: 'weak' }),
    reminder('today', { date: '2026-12-03', weight: 'strong' }),
    reminder('sunday', { deadline: '2026-12-06' }),
    reminder('later', { date: '2026-12-20', words: 'Call the plumber.' }),
    reminder('january', { date: '2027-01-04', weight: 'strong' }),
    reminder('nodate', { person: 'Karim' })
  ];
  const ids = (when: Parameters<typeof filterReminders>[1]['when'], importance: Parameters<typeof filterReminders>[1]['importance'] = [], query = '') =>
    filterReminders(list, { when, importance, query }, NOW).map((r) => r.id);

  it('keeps everything with no filter picked', () => {
    expect(ids([])).toHaveLength(list.length);
  });

  it('counts an overdue reminder in today, this week and this month', () => {
    expect(ids(['today'])).toEqual(['overdue', 'today']);
    expect(ids(['week'])).toEqual(['overdue', 'today', 'sunday']);
    expect(ids(['month'])).toEqual(['overdue', 'today', 'sunday', 'later']);
  });

  it('shows what any picked filter holds, and what matches the importance and the words', () => {
    expect(ids(['today', 'nodate'])).toEqual(['overdue', 'today', 'nodate']);
    expect(ids([], ['strong'])).toEqual(['today', 'january']);
    expect(ids([], [], 'plumber')).toEqual(['later']);
  });

  it('sorts each group by importance, keeping the date order among equals', () => {
    const sorted = sortSections([{ key: 'upcoming', title: 'Upcoming', reminders: list.slice(0, 5) }], 'importance');
    expect(sorted[0].reminders.map((r) => r.id)).toEqual(['today', 'january', 'sunday', 'later', 'overdue']);
  });
});
