// A person's reminders as their page shows them: each one the reminder in words (which the reminder agent writes) and
// its settings, in the groups the design gives them (shown here as the panel's tabs: Details, Schedule, Follow-up, History).
// Here: how the list is grouped, how a setting reads, and how it is filtered and sorted. Pure: no Svelte.
import { clock, day, dayOf, shortDate, weekday } from '$kit/format/time';

export type Standing = 'open' | 'done' | 'dropped' | 'paused';
export type DayPart = 'morning' | 'afternoon' | 'evening' | 'night';
export type Weight = 'weak' | 'medium' | 'strong';
export type Unit = 'hours' | 'days' | 'weeks' | 'months' | 'years';

export const STANDING_LABEL: Record<Standing, string> = { open: 'Open', done: 'Done', dropped: 'Dropped', paused: 'Paused' };
export const WEIGHT_LABEL: Record<Weight, string> = { weak: 'Weak', medium: 'Medium', strong: 'Strong' };
export const DAY_PART_LABEL: Record<DayPart, string> = {
  morning: 'In the morning',
  afternoon: 'In the afternoon',
  evening: 'In the evening',
  night: 'At night'
};
/** The same, short, for a choice side by side. */
export const DAY_PART_SHORT: Record<DayPart, string> = { morning: 'Morning', afternoon: 'Afternoon', evening: 'Evening', night: 'Night' };
export const UNIT_LABEL: Record<Unit, string> = { hours: 'Hours', days: 'Days', weeks: 'Weeks', months: 'Months', years: 'Years' };
const UNIT_ONE: Record<Unit, string> = { hours: 'hour', days: 'day', weeks: 'week', months: 'month', years: 'year' };
export const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'] as const;
const WEEKDAY_NAMES = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'] as const;
/** Which weekday of the month: 1 to 4, or -1 for the last. */
export const NTH_LABEL: Record<number, string> = { 1: 'first', 2: 'second', 3: 'third', 4: 'fourth', [-1]: 'last' };

/** The early alerts one can pick, nearest first. */
export const EARLY = [
  { key: '5m', label: '5 minutes before' },
  { key: '15m', label: '15 minutes before' },
  { key: '30m', label: '30 minutes before' },
  { key: '1h', label: 'An hour before' },
  { key: '2h', label: 'Two hours before' },
  { key: '1d', label: 'The day before' },
  { key: '2d', label: 'Two days before' },
  { key: '1w', label: 'A week before' }
] as const;
export type EarlyKey = (typeof EARLY)[number]['key'];

export interface Repeat {
  /** Every so many units, or a count in a week ("three times a week"). */
  rhythm: 'every' | 'timesAWeek';
  every: number;
  unit: Unit;
  /** With weeks: the chosen weekdays, 0 is Sunday; none means the date's own weekday. */
  weekdays: number[];
  /** With months: a day of the month, its last day, or a weekday of the month. */
  monthOn: 'day' | 'last' | 'weekday';
  monthDay: number;
  nth: number;
  nthWeekday: number;
  timesAWeek: number;
  /** Counted from the date, or from when you did it (the AC filter: 3 months after you changed it). */
  from: 'date' | 'done';
  ends: 'never' | 'date' | 'count';
  endDate: string;
  endCount: number;
  /** The one coming time that is skipped (YYYY-MM-DD), '' when none. */
  skip: string;
}

/** One line of a reminder's history: when it was brought up, and what you said about it. */
export interface RecordLine {
  at: number;
  text: string;
}

/** A day is YYYY-MM-DD and a time HH:MM; '' is not set. */
export interface Reminder {
  id: string;
  // What
  title: string;
  /** The reminder in words, the full story as the reminder agent wrote it. */
  words: string;
  person: string;
  place: string;
  // When
  /** The date; for a repeating reminder, its next time. */
  date: string;
  time: string;
  /** A part of the day instead of a time. */
  dayPart: DayPart | '';
  deadline: string;
  // Early
  early: EarlyKey[];
  // Repeat
  repeat: Repeat | null;
  // Weight
  weight: Weight;
  // Status
  standing: Standing;
  /** Its history. */
  record: RecordLine[];
  // Follow-up
  keptBy: 'you' | 'hiro';
  followsUp: boolean;
  /** When the reminder agent reads it again (epoch milliseconds); null when it follows up nothing or has none set. */
  nextLook: number | null;
  /** A setting was changed on the page, and the agent has not brought the words in line yet. */
  wordsBehind: boolean;
  /** The reminder agent's five aspects, one short line each ('' = not written yet), and how long it stays worth
   * saying after its time, in minutes (0 = the house's default). Read only. */
  aspects: Aspects;
  staysWorth: number;
}

export interface Aspects {
  howEarly: string;
  done: string;
  timeDoes: string;
  importance: string;
  asked: string;
}

/** What a newly switched-on repeat starts as: every week. */
export function blankRepeat(): Repeat {
  return {
    rhythm: 'every',
    every: 1,
    unit: 'weeks',
    weekdays: [],
    monthOn: 'day',
    monthDay: 1,
    nth: 1,
    nthWeekday: 5,
    timesAWeek: 3,
    from: 'date',
    ends: 'never',
    endDate: '',
    endCount: 10,
    skip: ''
  };
}

/** "3:00 PM" from "15:00". */
export function timeText(hm: string): string {
  const [h, m] = hm.split(':').map(Number);
  return clock(new Date(2000, 0, 1, h, m));
}

/** "Tue, Dec 8", with the year when it is another one. */
export const dayText = (ymd: string, now: number) => `${weekday(dayOf(ymd))}, ${shortDate(dayOf(ymd), false, now)}`;

/** "Today", "Tomorrow", or "Tue, Dec 8". */
export const dayWord = (ymd: string, now: number) => day(dayOf(ymd), now);

/** "Mon and Thu"; "Mon, Wed and Fri". */
export function listText(items: string[]): string {
  if (items.length < 2) return items.join('');
  return `${items.slice(0, -1).join(', ')} and ${items[items.length - 1]}`;
}

/** "1st", "2nd", "23rd". */
export function nthDay(n: number): string {
  const tens = n % 100;
  if (tens >= 11 && tens <= 13) return `${n}th`;
  return `${n}${({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[n % 10] ?? 'th'}`;
}

/** The date with its time or part of the day: "Tomorrow, 3:00 PM", "Today, in the evening"; '' with no date. */
export function whenText(r: Reminder, now: number): string {
  if (!r.date) return '';
  const d = dayWord(r.date, now);
  if (r.time) return `${d}, ${timeText(r.time)}`;
  if (r.dayPart) return `${d}, ${DAY_PART_LABEL[r.dayPart].toLowerCase()}`;
  return d;
}

/** "The day before, and an hour before". */
export function earlyText(keys: EarlyKey[]): string {
  const labels = EARLY.filter((e) => keys.includes(e.key))
    .reverse()
    .map((e, i) => (i === 0 ? e.label : e.label.toLowerCase()));
  return labels.length < 2 ? labels.join('') : `${labels.slice(0, -1).join(', ')}, and ${labels[labels.length - 1]}`;
}

/** A span of minutes in words: "15 minutes", "2 hours", "1 day 6 hours". */
export function spanText(minutes: number): string {
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor((minutes % 1440) / 60);
  const mins = minutes % 60;
  const part = (n: number, unit: string) => (n ? `${n} ${unit}${n === 1 ? '' : 's'}` : '');
  return [part(days, 'day'), part(hours, 'hour'), part(mins, 'minute')].filter(Boolean).join(' ');
}

/** One aspect as the Aspects tab shows it: its name, the reminder agent's words, and the setting that follows from it. */
export interface AspectRow {
  label: string;
  words: string;
  setting: string;
}

/** The five aspects of a reminder, in the requirements' order, each with the setting code acts on ('' = none). */
export function aspectRows(r: Reminder): AspectRow[] {
  const a = r.aspects;
  return [
    { label: 'How early it is worth raising', words: a.howEarly, setting: r.early.length ? `Early alerts: ${earlyText(r.early)}` : 'No early alert' },
    { label: 'What done looks like', words: a.done, setting: '' },
    {
      label: 'What time does to it',
      words: a.timeDoes,
      setting: r.staysWorth ? `Worth saying until ${spanText(r.staysWorth)} after its time` : "Worth saying for the house's default time after its time"
    },
    { label: 'Importance', words: a.importance, setting: `Importance: ${WEIGHT_LABEL[r.weight]}` },
    { label: 'Asked for', words: a.asked, setting: r.keptBy === 'hiro' ? "Added by: Hiro's idea" : 'Added by: you' }
  ];
}

/** "Every week on Mon and Thu", "Every 3 months, counted from when you did it", "3 times a week, until Tue, Dec 8". */
export function repeatText(r: Repeat, now: number): string {
  let s: string;
  if (r.rhythm === 'timesAWeek') s = `${r.timesAWeek} times a week`;
  else {
    s = r.every === 1 ? `Every ${UNIT_ONE[r.unit]}` : `Every ${r.every} ${r.unit}`;
    if (r.unit === 'weeks' && r.weekdays.length) s += ` on ${listText([...r.weekdays].sort().map((d) => WEEKDAYS[d]))}`;
    if (r.unit === 'months') {
      if (r.monthOn === 'last') s += ' on the last day';
      else if (r.monthOn === 'weekday') s += ` on the ${NTH_LABEL[r.nth]} ${WEEKDAY_NAMES[r.nthWeekday]}`;
      else s += ` on the ${nthDay(r.monthDay)}`;
    }
  }
  if (r.from === 'done') s += ', counted from when you did it';
  if (r.ends === 'date' && r.endDate) s += `, until ${dayText(r.endDate, now)}`;
  if (r.ends === 'count') s += `, ${r.endCount} times in all`;
  return s;
}

export type SectionKey = 'today' | 'upcoming' | 'nodate' | 'paused' | 'closed';

export interface Section {
  key: SectionKey;
  title: string;
  reminders: Reminder[];
}

const SECTION_TITLES: Record<SectionKey, string> = {
  today: 'Today',
  upcoming: 'Upcoming',
  nodate: 'No date',
  paused: 'Paused',
  closed: 'Done and dropped'
};

const pad = (n: number) => String(n).padStart(2, '0');
export const ymdOf = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

/** The day that places a reminder in the list: its date, else its deadline; '' when it has neither. */
export const listDay = (r: Reminder) => r.date || r.deadline;

/** When it closed: the last line of its history. */
export const closedAt = (r: Reminder) => r.record[r.record.length - 1]?.at ?? 0;

/**
 * The list, grouped the way Things groups it: what falls today (or is overdue), what is upcoming by its day, what no
 * date brings back (a person, a place or a subject does), what is paused, and what closed. Each group in order of its
 * day; a group with nothing in it is left out.
 */
export function organise(reminders: Reminder[], now: number): Section[] {
  const today = ymdOf(new Date(now));
  const open = reminders.filter((r) => r.standing === 'open');
  const byDay = (a: Reminder, b: Reminder) =>
    listDay(a).localeCompare(listDay(b)) || (a.time || a.dayPart || '~').localeCompare(b.time || b.dayPart || '~');
  const groups: Record<SectionKey, Reminder[]> = {
    today: open.filter((r) => listDay(r) && listDay(r) <= today).sort(byDay),
    upcoming: open.filter((r) => listDay(r) > today).sort(byDay),
    nodate: open.filter((r) => !listDay(r)),
    paused: reminders.filter((r) => r.standing === 'paused'),
    closed: reminders.filter((r) => r.standing === 'done' || r.standing === 'dropped').sort((a, b) => closedAt(b) - closedAt(a))
  };
  return (Object.keys(SECTION_TITLES) as SectionKey[])
    .map((key) => ({ key, title: SECTION_TITLES[key], reminders: groups[key] }))
    .filter((s) => s.reminders.length > 0);
}

/**
 * What the line shows at its right, in the app's way: "Today", "Tomorrow", "Yesterday", then the date ("Tue, Dec 8"),
 * with the time when it has one; "Before tomorrow" for a deadline alone; the day it closed for a closed one.
 */
export function lineDate(r: Reminder, section: SectionKey, now: number): string {
  if (section === 'closed') return day(closedAt(r), now);
  if (r.date) return whenText(r, now);
  if (r.deadline) {
    const d = dayWord(r.deadline, now);
    return `Before ${['Today', 'Tomorrow', 'Yesterday'].includes(d) ? d.toLowerCase() : d}`;
  }
  return '';
}

/** The quick filters on time. Several picked show what any of them holds; none picked shows everything. */
export type WhenFilter = 'today' | 'week' | 'month' | 'nodate';
export const WHEN_FILTER_LABEL: Record<WhenFilter, string> = { today: 'Today', week: 'This week', month: 'This month', nodate: 'No date' };

export interface Filters {
  when: WhenFilter[];
  importance: Weight[];
  query: string;
}

export type SortBy = 'date' | 'importance';
export const SORT_LABEL: Record<SortBy, string> = { date: 'By date', importance: 'By importance' };

/** The last day of this week (Sunday, the week starting on Monday) and of this month. */
function weekEnd(now: number): string {
  const d = new Date(now);
  d.setDate(d.getDate() + ((7 - d.getDay()) % 7));
  return ymdOf(d);
}
function monthEnd(now: number): string {
  const d = new Date(now);
  return ymdOf(new Date(d.getFullYear(), d.getMonth() + 1, 0));
}

/** Whether a reminder falls in a time filter. An overdue one counts in today, this week and this month. */
export function inWhen(r: Reminder, when: WhenFilter, now: number): boolean {
  const d = listDay(r);
  if (when === 'nodate') return !d;
  if (!d) return false;
  const until = when === 'today' ? ymdOf(new Date(now)) : when === 'week' ? weekEnd(now) : monthEnd(now);
  return d <= until;
}

/** The reminders the filters keep: any picked time filter, any picked importance, and the words in the title or prompt. */
export function filterReminders(reminders: Reminder[], f: Filters, now: number): Reminder[] {
  const q = f.query.trim().toLowerCase();
  return reminders.filter(
    (r) =>
      (f.when.length === 0 || f.when.some((w) => inWhen(r, w, now))) &&
      (f.importance.length === 0 || f.importance.includes(r.weight)) &&
      (!q || r.title.toLowerCase().includes(q) || r.words.toLowerCase().includes(q))
  );
}

const WEIGHT_ORDER: Record<Weight, number> = { strong: 0, medium: 1, weak: 2 };

/** Each group of the list sorted by importance, the strongest first, keeping the date order among equals. */
export function sortSections(sections: Section[], by: SortBy): Section[] {
  if (by === 'date') return sections;
  return sections.map((s) => ({
    ...s,
    reminders: s.reminders
      .map((r, i) => ({ r, i }))
      .sort((a, b) => WEIGHT_ORDER[a.r.weight] - WEIGHT_ORDER[b.r.weight] || a.i - b.i)
      .map(({ r }) => r)
  }));
}
