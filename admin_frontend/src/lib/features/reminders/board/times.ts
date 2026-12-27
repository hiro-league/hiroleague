// The page's counts and lists over the times its reminders came round, and come round next. The core says what became of
// each. Pure: no Svelte.
import { dayOf } from '$kit/format/time';
import { WEEKDAY_NAMES, ymdOf, type Reminder, type TimeMark } from '../reminders-model';

export interface ReminderTime extends TimeMark {
  key: string;
  reminder: Reminder;
}

const MINUTE = 60_000;

/** A reminder's times, each with its reminder. */
export const timesOf = (r: Reminder): ReminderTime[] => r.times.map((t) => ({ ...t, key: `${r.id}@${t.at}`, reminder: r }));

/** The time a daily or weekly reminder has on a day after its next one; null on a day it doesn't fall. A rhythm its next
 * time alone doesn't settle (counted from when it was done, so many times a week, a number of times) has only its next. */
export function laterOn(next: ReminderTime, ymd: string): ReminderTime | null {
  const r = next.reminder;
  const rep = r.repeat;
  const from = ymdAt(next.at);
  if (!rep || rep.rhythm !== 'every' || rep.from === 'done' || rep.ends === 'count') return null;
  if (ymd <= from || ymd === rep.skip || (rep.ends === 'date' && rep.endDate && ymd > rep.endDate)) return null;
  const date = dayOf(ymd);
  const apart = Math.round((date.getTime() - dayOf(from).getTime()) / (24 * 60 * MINUTE));
  if (rep.unit === 'days') {
    if (apart % rep.every !== 0) return null;
  } else if (rep.unit === 'weeks') {
    const weekdays = rep.weekdays.length ? rep.weekdays : [dayOf(from).getDay()];
    // Weeks are counted from the Sunday before its next time
    const weeks = Math.floor((apart + dayOf(from).getDay()) / 7);
    if (!weekdays.includes(date.getDay()) || weeks % rep.every !== 0) return null;
  } else return null;
  const t = new Date(next.at);
  date.setHours(t.getHours(), t.getMinutes());
  return { ...next, key: `${r.id}@${date.getTime()}`, at: date.getTime(), state: 'coming' };
}

export const ymdAt = (at: number) => ymdOf(new Date(at));

export interface Score {
  done: number;
  total: number;
}

export const scoreOf = (times: ReminderTime[]): Score => ({ done: times.filter((t) => t.state === 'done').length, total: times.length });

/** The day `n` days from another. */
export function dayAfter(ymd: string, n: number): string {
  const d = dayOf(ymd);
  return ymdOf(new Date(d.getFullYear(), d.getMonth(), d.getDate() + n));
}

/** The seven days around one, which stands in the middle. */
export const daysAround = (ymd: string): string[] => Array.from({ length: 7 }, (_, i) => dayAfter(ymd, i - 3));

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

/** A day as a title and the line under it: "Saturday" over "December 26". */
export function dayTitle(ymd: string, now: number): { name: string; date: string } {
  const d = dayOf(ymd);
  const year = d.getFullYear() === new Date(now).getFullYear() ? '' : `, ${d.getFullYear()}`;
  return { name: WEEKDAY_NAMES[d.getDay()], date: `${MONTHS[d.getMonth()]} ${d.getDate()}${year}` };
}

/** A day's list with what is left to do on top, each part by its time. */
export const leftFirst = (times: ReminderTime[]): ReminderTime[] => {
  const over = (t: ReminderTime) => t.state === 'done' || t.state === 'missed';
  return [...times].sort((a, b) => Number(over(a)) - Number(over(b)) || a.at - b.at);
};

/** How many times in a row it was done, up to its last one that passed; today's still open doesn't break it. */
export function streakOf(times: ReminderTime[], today: string): number {
  const past = times.filter((t) => t.state !== 'coming' && !(t.state === 'unmarked' && ymdAt(t.at) === today));
  let n = 0;
  for (let i = past.length - 1; i >= 0 && past[i].state === 'done'; i--) n++;
  return n;
}

/** Times by their day, in the order given. */
export function byDay(times: ReminderTime[]): { ymd: string; times: ReminderTime[] }[] {
  const days = new Map<string, ReminderTime[]>();
  for (const t of times) {
    const ymd = ymdAt(t.at);
    const list = days.get(ymd);
    if (list) list.push(t);
    else days.set(ymd, [t]);
  }
  return [...days].map(([ymd, list]) => ({ ymd, times: list }));
}
