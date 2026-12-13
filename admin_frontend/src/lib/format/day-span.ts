// A span of whole days, as a page picks it on a calendar (components/page/DayRangePicker.svelte): AI usage and the
// Conversation journeys page. People read it through `spanLabel`, in the house format ($kit/format/time).
import { day, shortDate } from '$kit/format/time';

export interface DaySpan {
  from: number; // a midnight
  to: number; // the midnight after the last day
}

const DAY = 86_400_000;

/** The midnight `days` days from the one of `t`'s day. */
export const midnight = (t: number, days = 0) => {
  const d = new Date(t);
  return new Date(d.getFullYear(), d.getMonth(), d.getDate() + days).getTime();
};
export const daysIn = (s: DaySpan) => Math.round((s.to - s.from) / DAY);

/** "Today", "Mon, Nov 9" for one day; "Nov 3 – Nov 9" for more (the year when it isn't this one). */
export function spanLabel(s: DaySpan, now: number): string {
  if (daysIn(s) === 1) return day(s.from, now);
  return `${shortDate(s.from, false, now)} – ${shortDate(midnight(s.to, -1), false, now)}`;
}
