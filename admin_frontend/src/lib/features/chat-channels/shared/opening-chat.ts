import type { ChatChannelRow } from '$lib/api/chat-channels';

/** The chat to open when none is picked: the signed-in person's own (their last used, as the list is in that order),
 * never someone else's because it was used last. Someone with no chat of their own gets the last used one. */
export function openingChat<T extends Pick<ChatChannelRow, 'mine'>>(chats: readonly T[]): T | null {
  return chats.find((c) => c.mine) ?? chats[0] ?? null;
}
