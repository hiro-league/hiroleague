import { errorMessage } from '$kit/api/client';
import type { ToastKind } from '$kit/ui/toast.svelte';
import { setMessageEmoji, type ChatHistoryMessage, type MessageEmojis } from '$lib/api/chat-channels';
import { emojisOf, pressed } from '$lib/features/chat-channels/messages/message-emojis';
import type { ChatMessagesEngine } from '$lib/features/chat-channels/state/chat-messages-engine.svelte';
import { createEmojiSaves } from '$lib/features/chat-channels/state/emoji-saves';

type ChatEmojisOptions = {
  engine: ChatMessagesEngine;
  notify: (kind: ToastKind, message: string) => void;
};

/** The emojis of the open chat's messages: what each shows, and the person's own given or taken off. */
export function createChatEmojis({ engine, notify }: ChatEmojisOptions) {
  let pending = $state.raw<ReadonlyMap<string, string>>(new Map());
  const saves = createEmojiSaves({
    changed: (now) => (pending = now),
    saved: engine.setEmojis,
    failed: (error) => notify('error', errorMessage(error))
  });

  const shown = (message: ChatHistoryMessage): MessageEmojis => emojisOf(message, pending.get(message.id));

  function press(message: ChatHistoryMessage, emoji: string) {
    const { id, channel_id } = message;
    void saves.give(id, pressed(emoji, shown(message).person), (e) => setMessageEmoji(channel_id, id, e));
  }

  return { shown, press };
}
