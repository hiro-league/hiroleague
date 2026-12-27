// A reminder as the core keeps it (api/reminders.ts) and as the page edits it (reminders-model.ts), both ways. Pure.
//
// The page's choices are fewer than what the core can hold (eight early alerts, one skipped date, no start date), so a
// save keeps what the page can't show: a part the person didn't change goes back exactly as it came, and a changed one
// keeps the early alerts and skipped dates the page has no choice for.
import type { ReminderData, ReminderFieldsData, ReminderRepeatData } from '$lib/api/reminders';
import { blankRepeat, type EarlyKey, type Reminder, type Repeat, type Unit } from './reminders-model';

const EARLY_MINUTES: Record<EarlyKey, number> = { '5m': 5, '15m': 15, '30m': 30, '1h': 60, '2h': 120, '1d': 1440, '2d': 2880, '1w': 10080 };
const EARLY_OF = new Map(Object.entries(EARLY_MINUTES).map(([key, minutes]) => [minutes, key as EarlyKey]));
const DAYS = ['sun', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat'];
const UNITS: Record<ReminderRepeatData['unit'], Unit> = { hour: 'hours', day: 'days', week: 'weeks', month: 'months', year: 'years' };
const UNIT_OF = Object.fromEntries(Object.entries(UNITS).map(([one, many]) => [many, one])) as Record<Unit, ReminderRepeatData['unit']>;

/** The page's repeat from the core's. A month's day the core leaves to the date reads as the date's day. */
export function repeatOf(rep: ReminderRepeatData, date: string): Repeat {
  const blank = blankRepeat();
  const [nth, wd] = rep.month_weekday.trim().split(/\s+/);
  const dateDay = date ? Number(date.slice(8, 10)) : blank.monthDay;
  return {
    ...blank,
    rhythm: rep.times_per_week != null ? 'timesAWeek' : 'every',
    every: rep.every,
    unit: UNITS[rep.unit],
    weekdays: rep.weekdays.map((d) => DAYS.indexOf(d)).filter((i) => i >= 0),
    monthOn: rep.month_weekday ? 'weekday' : rep.month_day === -1 ? 'last' : 'day',
    monthDay: rep.month_day && rep.month_day > 0 ? rep.month_day : dateDay,
    nth: rep.month_weekday ? Number(nth) || blank.nth : blank.nth,
    nthWeekday: rep.month_weekday && DAYS.includes(wd) ? DAYS.indexOf(wd) : blank.nthWeekday,
    timesAWeek: rep.times_per_week ?? blank.timesAWeek,
    from: rep.counted_from,
    ends: rep.ends_on ? 'date' : rep.ends_after ? 'count' : 'never',
    endDate: rep.ends_on,
    endCount: rep.ends_after ?? blank.endCount,
    skip: rep.skip[0] ?? ''
  };
}

/** The core's repeat from the page's, keeping its start and the skipped dates after the first. */
function repeatData(r: Repeat, before: ReminderRepeatData | null): ReminderRepeatData {
  const kept = { starts: before?.starts ?? '', counted_from: r.from };
  const ends = { ends_on: r.ends === 'date' ? r.endDate : '', ends_after: r.ends === 'count' ? r.endCount : null };
  const skip = [r.skip, ...(before?.skip.slice(1) ?? [])].filter(Boolean);
  if (r.rhythm === 'timesAWeek') {
    return { every: 1, unit: 'week', weekdays: [], month_day: null, month_weekday: '', times_per_week: r.timesAWeek, ...kept, ...ends, skip };
  }
  const months = r.unit === 'months';
  return {
    every: r.every,
    unit: UNIT_OF[r.unit],
    weekdays: r.unit === 'weeks' ? [...r.weekdays].sort().map((d) => DAYS[d]) : [],
    month_day: months && r.monthOn === 'day' ? r.monthDay : months && r.monthOn === 'last' ? -1 : null,
    month_weekday: months && r.monthOn === 'weekday' ? `${r.nth} ${DAYS[r.nthWeekday]}` : '',
    times_per_week: null,
    ...kept,
    ...ends,
    skip
  };
}

/** The page's reminder from the core's. */
export function reminderOf(d: ReminderData): Reminder {
  const look = d.next_look ? Date.parse(d.next_look) : NaN;
  return {
    id: String(d.id),
    title: d.title,
    emoji: d.emoji,
    words: d.prompt,
    person: d.about_person,
    place: d.place,
    date: d.date,
    time: d.time,
    dayPart: d.part_of_day,
    deadline: d.deadline,
    early: d.early_alerts.flatMap((m) => EARLY_OF.get(m) ?? []),
    repeat: d.repeat ? repeatOf(d.repeat, d.date) : null,
    weight: d.importance,
    standing: d.status,
    record: d.history.map((h) => ({ at: Date.parse(h.at), text: h.text })),
    times: d.times.map((t) => ({ at: Date.parse(t.at), allDay: t.all_day, state: t.state })),
    keptBy: d.asked_by === 'hiro' ? 'hiro' : 'you',
    followsUp: d.follow_up,
    nextLook: Number.isNaN(look) ? null : look,
    wordsBehind: d.words_behind,
    aspects: {
      howEarly: d.aspects.how_early,
      done: d.aspects.done,
      timeDoes: d.aspects.time_does,
      importance: d.aspects.importance,
      asked: d.aspects.asked
    },
    staysWorth: d.stays_worth
  };
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** What a save sends for the page's edit of `before` (the core's reminder it was opened from). */
export function fieldsOf(r: Reminder, before: ReminderData): ReminderFieldsData {
  const shown = reminderOf(before);
  const hidden = before.early_alerts.filter((m) => !EARLY_OF.has(m));
  return {
    title: r.title,
    emoji: r.emoji,
    prompt: r.words,
    about_person: r.person,
    place: r.place,
    date: r.date,
    time: r.time,
    part_of_day: r.dayPart,
    deadline: r.deadline,
    early_alerts: same(r.early, shown.early) ? before.early_alerts : [...hidden, ...r.early.map((k) => EARLY_MINUTES[k])],
    repeat: same(r.repeat, shown.repeat) ? before.repeat : r.repeat && repeatData(r.repeat, before.repeat),
    importance: r.weight,
    asked_by: before.asked_by,
    follow_up: r.followsUp,
    // Nothing on the page sets the next look; with "Hiro follows up" off there is none
    next_look: r.followsUp ? before.next_look : '',
    // The reminder agent's reading of how long it stays worth saying: nothing on the page changes it
    stays_worth: before.stays_worth,
    // The agent's words: nothing on the page changes them
    aspects: before.aspects
  };
}
