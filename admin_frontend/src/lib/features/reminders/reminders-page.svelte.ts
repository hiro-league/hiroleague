// The Your reminders page: the person's reminders from the core, and the one open in the side panel. A save and a mark go
// to the core, which answers the reminder as it is then (its history, its times, and whether its words are behind its
// settings).
import { editReminder, listReminders, markReminder, type ReminderAnswer, type ReminderData, type ReminderStatus } from '$lib/api/reminders';
import { Draft } from '$kit/state/draft.svelte';
import { poll } from '$kit/state/poll.svelte';
import { Resource } from '$kit/state/resource.svelte';
import { LIST_EVERY_MS, STATUS_EVERY_MS } from '$lib/state/refresh';
import { fieldsOf, reminderOf } from './reminders-data';
import type { Reminder } from './reminders-model';

export class RemindersPage {
  /** Moves by itself, so what was coming is late in time, and today is today after midnight. */
  now = $state(Date.now());
  readonly list = new Resource(listReminders, { every: LIST_EVERY_MS });
  readonly reminders: Reminder[] = $derived((this.list.data?.reminders ?? []).map(reminderOf));

  /** The reminder open in the side panel; the panel asks before unsaved changes are lost. */
  editing = $state(false);
  readonly form = new Draft<Reminder | null>(null, {
    guard: false,
    save: async (edited) => (edited ? this.#keep(edited) : undefined)
  });

  constructor() {
    poll(() => (this.now = Date.now()), STATUS_EVERY_MS);
  }

  open = (reminder: Reminder) => {
    this.form.load(reminder, true);
    this.editing = true;
  };

  save = async () => {
    if (await this.form.save()) this.editing = false;
  };

  /** Saves what became of some of a reminder's times (epoch milliseconds). `answered` runs as the core's answer goes in
   * the list, so nothing shows in between. */
  async mark(id: string, times: number[], answer: ReminderAnswer, answered: () => void): Promise<void> {
    const at = times.map((t) => new Date(t).toISOString());
    const saved = await markReminder(this.#data(id).id, at, answer);
    answered();
    this.#show(saved);
  }

  /** Saves an edited reminder; resolves with it as saved. */
  async #keep(edited: Reminder): Promise<Reminder> {
    const before = this.#data(edited.id);
    const saved = await editReminder(before.id, fieldsOf(edited, before), edited.standing as ReminderStatus);
    this.#show(saved);
    return reminderOf(saved);
  }

  #show(saved: ReminderData) {
    const all = this.list.data?.reminders ?? [];
    this.list.set({ reminders: all.map((r) => (r.id === saved.id ? saved : r)) });
  }

  #data(id: string): ReminderData {
    const found = this.list.data?.reminders.find((r) => String(r.id) === id);
    if (!found) throw new Error('This reminder is no longer in the list.');
    return found;
  }
}
