import { clearChatMessages, listChatChannels, type ChatChannelRow } from '$lib/api/chat-channels';
import type { Person } from '$lib/api/people';
import { Action } from '$kit/state/action.svelte';
import { Resource } from '$kit/state/resource.svelte';
import { LIST_EVERY_MS } from '$lib/state/refresh';
import type { Notify } from '$kit/ui/toast.svelte';
import { chatsOf } from '../person-chats';

/**
 * Each person's chats with Hiro on the People page: opened from their line, and emptied from their own box, behind a
 * question. `emptied` tells the chat itself (one engine for the page and the floating window), which may be showing them.
 */
export class PersonChats {
  #chats = new Resource(() => listChatChannels(), { every: LIST_EVERY_MS });
  #removing = new Action();
  #notify: Notify;
  #emptied: () => void;

  /** Whose messages the question open now is about. */
  asked = $state<Person | null>(null);

  constructor(notify: Notify, emptied: () => void) {
    this.#notify = notify;
    this.#emptied = emptied;
  }

  of = (person: Person): ChatChannelRow[] => chatsOf(person, this.#chats.data ?? []);

  get busy() {
    return this.#removing.busy;
  }

  cancel = () => {
    if (!this.busy) this.asked = null;
  };

  remove = async () => {
    const person = this.asked;
    if (!person) return;
    const chats = this.of(person);
    await this.#removing.run(async () => {
      for (const chat of chats) await clearChatMessages(chat.id);
      this.#notify('success', `Removed all of ${person.name}'s messages.`);
    });
    if (this.#removing.error) this.#notify('error', this.#removing.error);
    this.asked = null;
    this.#emptied();
    await this.#chats.reload();
  };
}
