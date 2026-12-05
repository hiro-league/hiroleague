// mockup: the Your reminders page. The list, its filters and sorting, and the one reminder open in the side panel.
// The reminders are mock data (mock-reminders.ts) kept in this page only: a save changes the list here and nothing
// else.
import { Draft } from '$kit/state/draft.svelte';
import { mockReminders } from './mock-reminders';
import {
  filterReminders,
  organise,
  saved,
  sortSections,
  type Filters,
  type Reminder,
  type SortBy
} from './reminders-model';

/** How long a ticked line stays where it is before it moves. */
const SETTLE_MS = 1500;

export class RemindersPage {
  readonly now = Date.now();
  reminders = $state<Reminder[]>(mockReminders(this.now));

  filters = $state<Filters>({ when: [], importance: [], query: '' });
  sortBy = $state<SortBy>('date');
  readonly sections = $derived(sortSections(organise(filterReminders(this.reminders, this.filters, this.now), this.now), this.sortBy));
  readonly filtering = $derived(this.filters.when.length > 0 || this.filters.importance.length > 0 || this.filters.query.trim() !== '');

  /** The reminder open in the side panel; the panel asks before unsaved changes are lost. */
  editing = $state(false);
  readonly form = new Draft<Reminder | null>(null, {
    guard: false,
    save: (edited) => {
      if (!edited) return Promise.resolve();
      return Promise.resolve(this.keep(edited));
    }
  });

  open = (reminder: Reminder) => {
    this.form.load(reminder, true);
    this.editing = true;
  };

  save = async () => {
    if (await this.form.save()) this.editing = false;
  };

  /**
   * Lines just ticked or unticked: they show the new state where they are, and move to their new group a moment later,
   * so the person sees what they did. Ticking again before then takes it back.
   */
  settling = $state<Record<string, ReturnType<typeof setTimeout>>>({});

  /** The tick box on a line: done, or open again, after a moment where it stands. */
  setDone = (reminder: Reminder, done: boolean) => {
    const waiting = this.settling[reminder.id];
    if (waiting) {
      clearTimeout(waiting);
      delete this.settling[reminder.id];
      return;
    }
    this.settling[reminder.id] = setTimeout(() => {
      delete this.settling[reminder.id];
      this.keep({ ...reminder, standing: done ? 'done' : 'open' });
    }, SETTLE_MS);
  };

  clearFilters = () => {
    this.filters = { when: [], importance: [], query: '' };
  };

  /** Writes an edited reminder into the list, as a save leaves it. */
  private keep(edited: Reminder): Reminder | undefined {
    const before = this.reminders.find((r) => r.id === edited.id);
    if (!before) return undefined;
    const after = saved(before, edited, this.now);
    this.reminders = this.reminders.map((r) => (r.id === after.id ? after : r));
    return after;
  }
}
