// Your reminders (Hiro Row 1 - Mind A, plain reminders): the signed-in person's own reminders, listed and edited.
// Answered by the core (admin_svelte/routes/reminders.py); the shapes follow its ReminderOut.
import { api } from '$kit/api/client';

export type ReminderStatus = 'open' | 'done' | 'dropped' | 'paused';

/** How a reminder comes round again, as the core keeps it. */
export type ReminderRepeatData = {
  every: number;
  unit: 'hour' | 'day' | 'week' | 'month' | 'year';
  /** 'mon' … 'sun', for a weekly repeat. */
  weekdays: string[];
  /** A day of the month; -1 is its last day. */
  month_day: number | null;
  /** A weekday of the month: "1 fri" is the first Friday, "-1 mon" the last Monday. */
  month_weekday: string;
  times_per_week: number | null;
  counted_from: 'date' | 'done';
  starts: string;
  ends_on: string;
  ends_after: number | null;
  /** Dates skipped once, YYYY-MM-DD. */
  skip: string[];
};

/** The reminder agent's judgment of a reminder's five aspects, one short line each ('' = not written yet). */
export type ReminderAspectsData = {
  how_early: string;
  done: string;
  time_does: string;
  importance: string;
  asked: string;
};

/** A reminder's words and fields, as a save sends them. */
export type ReminderFieldsData = {
  title: string;
  /** One emoji that shows what it is about; '' while none was chosen. */
  emoji: string;
  prompt: string;
  about_person: string;
  place: string;
  /** YYYY-MM-DD, the house's day; '' for none. */
  date: string;
  /** HH:MM, 24-hour; '' for none. */
  time: string;
  part_of_day: '' | 'morning' | 'afternoon' | 'evening' | 'night';
  deadline: string;
  /** Minutes before its moment. */
  early_alerts: number[];
  repeat: ReminderRepeatData | null;
  importance: 'weak' | 'medium' | 'strong';
  asked_by: 'person' | 'hiro';
  follow_up: boolean;
  /** UTC ISO; '' for none. */
  next_look: string;
  /** Minutes after its time it is still worth saying (the reminder agent's reading); 0 = the house's default. */
  stays_worth: number;
  /** Read only: the page sends them back as they came. */
  aspects: ReminderAspectsData;
};

/** What became of one time a reminder came round; `unmarked`: its time passed, and nobody said. */
export type ReminderTimeState = 'done' | 'missed' | 'unmarked' | 'coming';
export type ReminderAnswer = Exclude<ReminderTimeState, 'coming'>;

/** One time a reminder came round, or comes round next. `at` is UTC ISO, and names it. */
export type ReminderTimeData = { at: string; all_day: boolean; state: ReminderTimeState };

export type ReminderData = ReminderFieldsData & {
  id: number;
  status: ReminderStatus;
  /** A setting changed on the page since the reminder agent last wrote the words. */
  words_behind: boolean;
  created_at: string;
  updated_at: string;
  closed_at: string;
  /** What happened to it, the oldest first; `at` is UTC ISO. */
  history: { at: string; text: string }[];
  /** Each time it came round and the one coming, the oldest first. */
  times: ReminderTimeData[];
};

export type RemindersData = { reminders: ReminderData[] };

export const listReminders = (signal?: AbortSignal) => api<RemindersData>('reminders', { signal });

/** Save the person's edit of one reminder; answers it as saved, its history included. */
export const editReminder = (id: number, reminder: ReminderFieldsData, status: ReminderStatus) =>
  api<ReminderData>(`reminders/${id}`, { method: 'PUT', body: { reminder, status } });

/** Say what became of some of one reminder's times (each as the list gives it), `unmarked` to take it back; answers it
 * as saved. */
export const markReminder = (id: number, times: string[], answer: ReminderAnswer) =>
  api<ReminderData>(`reminders/${id}/times`, { method: 'POST', body: { times, answer } });
