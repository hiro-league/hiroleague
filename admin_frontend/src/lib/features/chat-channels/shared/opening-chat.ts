import type { ChatChannelRow } from '$lib/api/chat-channels';

/** The chat to open when none is picked: the signed-in person's own (their last used, as the list is in that order),
 * never someone else's because it was used last. Someone with no chat of their own gets the last used one. */
export function openingChat<T extends Pick<ChatChannelRow, 'mine'>>(chats: readonly T[]): T | null {
  return ownChat(chats) ?? chats[0] ?? null;
}

/** The signed-in person's own chat, the last used one; null before they first write to Hiro. */
export function ownChat<T extends Pick<ChatChannelRow, 'mine'>>(chats: readonly T[]): T | null {
  return chats.find((c) => c.mine) ?? null;
}

/** Whether a chat is someone else's, for a person who has one of their own to go back to. */
export function someoneElses(chat: Pick<ChatChannelRow, 'mine'> | null, chats: readonly Pick<ChatChannelRow, 'mine'>[]): boolean {
  return chat !== null && !chat.mine && ownChat(chats) !== null;
}
