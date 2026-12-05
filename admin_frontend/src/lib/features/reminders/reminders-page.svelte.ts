// The Your reminders page: the person's reminders from the core, their filters and sorting, and the one reminder open
// in the side panel. A save goes to the core, which answers the reminder as saved (its history, and whether its words
// are behind its settings).
import { editReminder, listReminders, type ReminderData, type ReminderStatus } from '$lib/api/reminders';
import { errorMessage } from '$kit/api/client';
import { Draft } from '$kit/state/draft.svelte';
import { Resource } from '$kit/state/resource.svelte';
import { toast } from '$kit/ui/toast.svelte';
import { fieldsOf, reminderOf } from './reminders-data';
import { filterReminders, organise, sortSections, type Filters, type Reminder, type SortBy } from './reminders-model';

/** How long a ticked line stays where it is before it moves. */
const SETTLE_MS = 1500;

export class RemindersPage {
  readonly now = Date.now();
  readonly list = new Resource(listReminders);
  readonly reminders = $derived((this.list.data?.reminders ?? []).map(reminderOf));

  filters = $state<Filters>({ when: [], importance: [], query: '' });
  sortBy = $state<SortBy>('date');
  readonly sections = $derived(sortSections(organise(filterReminders(this.reminders, this.filters, this.now), this.now), this.sortBy));
  readonly filtering = $derived(this.filters.when.length > 0 || this.filters.importance.length > 0 || this.filters.query.trim() !== '');

  /** The reminder open in the side panel; the panel asks before unsaved changes are lost. */
  editing = $state(false);
  readonly form = new Draft<Reminder | null>(null, {
    guard: false,
    save: async (edited) => (edited ? this.keep(edited) : undefined)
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
      const settled = () => delete this.settling[reminder.id];
      this.keep({ ...reminder, standing: done ? 'done' : 'open' }, settled).catch((e) => {
        settled();
        toast.error(errorMessage(e));
      });
    }, SETTLE_MS);
  };

  clearFilters = () => {
    this.filters = { when: [], importance: [], query: '' };
  };

  /** Saves an edited reminder and puts the core's answer in the list; resolves with it as saved. `answered` runs as the
   * answer goes in, so a ticked line moves in the same step. */
  private async keep(edited: Reminder, answered?: () => void): Promise<Reminder> {
    const before = this.#data(edited.id);
    if (!before) throw new Error('This reminder is no longer in the list. Reload the page.');
    const answer = await editReminder(before.id, fieldsOf(edited, before), edited.standing as ReminderStatus);
    const all = this.list.data?.reminders ?? [];
    answered?.();
    this.list.set({ reminders: all.map((r) => (r.id === answer.id ? answer : r)) });
    return reminderOf(answer);
  }

  #data(id: string): ReminderData | undefined {
    return this.list.data?.reminders.find((r) => String(r.id) === id);
  }
}
