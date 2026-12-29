// The Reminders page's lists over the person's reminders, what filters them, and the ticks. A tick shows at once and is
// saved right away; one that couldn't be saved goes back, and says why.
import { errorMessage } from '$kit/api/client';
import { toast } from '$kit/ui/toast.svelte';
import type { ReminderAnswer, ReminderTimeState } from '$lib/api/reminders';
import type { Reminder } from '../reminders-model';
import { ymdOf } from '../reminders-model';
import type { RemindersPage } from '../reminders-page.svelte';
import { namedIn, names } from './names';
import { byDay, daysAround, laterOn, leftFirst, timesOf, ymdAt, type ReminderTime } from './times';

/** How long a line whose times are all answered stays, so the person sees what they did. */
const SETTLE_MS = 1400;

export class RemindersBoard {
  query = $state('');
  /** Only the strong ones. */
  important = $state(false);
  /** The person and the place picked, by their key; '' is any. */
  person = $state('');
  place = $state('');
  #hiros = $state(false);
  // Null is today, whichever day that has become
  #day = $state<string | null>(null);
  #page: RemindersPage;
  /** Ticks on their way to the core, by their time; `tick` tells which one, since a later one may be on the same time. */
  #marks = $state<Record<string, { state: ReminderTimeState; tick: number }>>({});
  #ticks = 0;
  /** A reminder's saves go one after the other, so the last tick is the one kept. */
  #saving = new Map<string, Promise<void>>();
  /** Old times answered while their line is still there, so a mistake is taken back where it was made. */
  #justAnswered = $state<Record<string, true>>({});
  #leaving = new Map<string, ReturnType<typeof setTimeout>>();

  constructor(page: RemindersPage) {
    this.#page = page;
  }

  get now(): number {
    return this.#page.now;
  }
  readonly today = $derived.by(() => ymdOf(new Date(this.now)));
  /** The day the top card shows. */
  get day(): string {
    return this.#day ?? this.today;
  }
  set day(ymd: string) {
    this.#day = ymd === this.today ? null : ymd;
  }

  /** Hiro's own ideas, which the person never asked for, in place of the person's reminders. */
  get hiros(): boolean {
    return this.#hiros;
  }
  set hiros(on: boolean) {
    this.#hiros = on;
    // The two lists name other people and places
    this.person = '';
    this.place = '';
  }

  readonly #all = $derived.by(() => this.#page.reminders.filter((r) => (r.keptBy === 'hiro') === this.#hiros));
  readonly people = $derived.by(() => namedIn(this.#all, 'person', this.person));
  readonly places = $derived.by(() => namedIn(this.#all, 'place', this.place));
  readonly reminders = $derived.by(() => {
    const q = this.query.trim().toLowerCase();
    return this.#all.filter(
      (r) =>
        (!this.important || r.weight === 'strong') &&
        names(r, 'person', this.person) &&
        names(r, 'place', this.place) &&
        (!q || [r.title, r.words, r.person, r.place].some((s) => s.toLowerCase().includes(q)))
    );
  });
  readonly times = $derived.by(() => this.reminders.flatMap(timesOf).map((t) => ({ ...t, state: this.#marks[t.key]?.state ?? t.state })));

  /** The seven days on top, the picked one in their middle: picking one at the side brings the days past it. */
  readonly days = $derived.by(() => daysAround(this.day));
  readonly dayTimes = $derived.by(() => leftFirst(this.on(this.day)));

  /** What nobody answered from the days before today, one line a reminder. A line stays until each time is answered, and
   * a moment more. */
  readonly unanswered = $derived.by(() => {
    const old = this.times.filter((t) => ymdAt(t.at) < this.today && (t.state === 'unmarked' || this.#justAnswered[t.key]));
    return this.reminders
      .map((reminder) => ({ reminder, times: old.filter((t) => t.reminder.id === reminder.id) }))
      .filter((line) => line.times.length)
      .sort((a, b) => b.times.length - a.times.length);
  });
  readonly unansweredCount = $derived.by(() => this.unanswered.flatMap((l) => l.times).filter((t) => t.state === 'unmarked').length);

  /** What comes after today, by its day. */
  readonly coming = $derived.by(() =>
    byDay(this.times.filter((t) => t.state === 'coming' && ymdAt(t.at) > this.today).sort((a, b) => a.at - b.at))
  );
  readonly undated = $derived.by(() => this.reminders.filter((r) => r.standing === 'open' && !r.date && !r.deadline));
  readonly paused = $derived.by(() => this.reminders.filter((r) => r.standing === 'paused'));

  /** The repeating ones, with the times each has had, and its next: today's, while it isn't marked. */
  readonly routines = $derived.by(() =>
    this.reminders
      .filter((r) => r.repeat && r.standing === 'open')
      .map((reminder) => {
        const all = this.times.filter((t) => t.reminder.id === reminder.id);
        const next = all.find((t) => t.state === 'coming' || (t.state === 'unmarked' && ymdAt(t.at) === this.today));
        return { reminder, next, times: all.filter((t) => t.state !== 'coming') };
      })
      .sort((a, b) => b.times.length - a.times.length)
  );

  /** Everything that was done or let go, each time on its own, the latest first. */
  readonly closed = $derived.by(() => this.times.filter((t) => t.state === 'done' || t.state === 'missed').sort((a, b) => b.at - a.at));

  on(ymd: string): ReminderTime[] {
    const times = this.times.filter((t) => ymdAt(t.at) === ymd);
    if (ymd > this.today) {
      // The core gives a repeating one's next time only; the days after it are worked out here
      for (const { next } of this.routines) {
        const later = next && laterOn(next, ymd);
        if (later && !times.some((t) => t.key === later.key)) times.push(later);
      }
    }
    return times.sort((a, b) => a.at - b.at);
  }

  backToToday = () => {
    this.day = this.today;
  };

  open = (reminder: Reminder) => this.#page.open(reminder);

  /** Mark a time, or take the mark back when it already has it. */
  mark = (time: ReminderTime, state: 'done' | 'missed') => {
    this.#set([time], time.state === state ? 'unmarked' : state);
  };

  /** Answer all that is left on a line. */
  markRest = (times: ReminderTime[], state: 'done' | 'missed') => this.#set(times.filter((t) => t.state === 'unmarked'), state);

  #set(times: ReminderTime[], state: ReminderAnswer) {
    for (const id of new Set(times.map((t) => t.reminder.id))) {
      const mine = times.filter((t) => t.reminder.id === id);
      for (const t of mine) if (t.state === 'unmarked') this.#justAnswered[t.key] = true;
      this.#save(id, mine, state);
      this.#settle(id);
    }
  }

  #save(id: string, times: ReminderTime[], state: ReminderAnswer) {
    const tick = ++this.#ticks;
    for (const t of times) this.#marks[t.key] = { state: state === 'unmarked' && t.at > this.now ? 'coming' : state, tick };
    const settled = () => {
      for (const t of times) if (this.#marks[t.key]?.tick === tick) delete this.#marks[t.key];
    };
    const at = times.map((t) => t.at);
    const before = this.#saving.get(id) ?? Promise.resolve();
    const saving = before
      .then(() => this.#page.mark(id, at, state, settled))
      .catch((e: unknown) => {
        settled();
        toast.error(errorMessage(e));
        void this.#page.list.reload(); // it may have changed elsewhere
      });
    this.#saving.set(id, saving);
  }

  /** A line with nothing left to answer goes after a moment. */
  #settle(id: string) {
    clearTimeout(this.#leaving.get(id));
    this.#leaving.delete(id);
    const line = this.unanswered.find((l) => l.reminder.id === id);
    if (!line || line.times.some((t) => t.state === 'unmarked')) return;
    this.#leaving.set(
      id,
      setTimeout(() => line.times.forEach((t) => delete this.#justAnswered[t.key]), SETTLE_MS)
    );
  }
}
