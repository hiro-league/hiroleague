import type { ChatChannelRow } from '$lib/api/chat-channels';
import type { Person } from '$lib/api/people';

/** A person's own chats with Hiro, the last used first (the core's order). */
export function chatsOf<T extends Pick<ChatChannelRow, 'person_id'>>(person: Pick<Person, 'person_id'>, chats: readonly T[]): T[] {
  return chats.filter((c) => c.person_id === person.person_id);
}
