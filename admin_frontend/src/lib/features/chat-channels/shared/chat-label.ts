import type { ChatChannelRow } from '$lib/api/chat-channels';

/** A chat as a list of everyone's chats names it. Each person's own chat is named General, so the person comes first;
 * a chat whose person isn't known keeps its number, to tell it from the others. */
export function chatLabel(chat: Pick<ChatChannelRow, 'id' | 'name' | 'person_name'>): string {
  const person = chat.person_name?.trim();
  return person ? `${person} · ${chat.name}` : `${chat.name} (id ${chat.id})`;
}
