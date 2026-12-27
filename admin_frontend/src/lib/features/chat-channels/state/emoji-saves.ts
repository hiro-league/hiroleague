import type { MessageEmojis } from '$lib/api/chat-channels';

type EmojiSavesOptions = {
  /** The emojis still being saved, by message: a new map at each change. */
  changed: (pending: ReadonlyMap<string, string>) => void;
  saved: (messageId: string, emojis: MessageEmojis) => void;
  failed: (error: unknown) => void;
};

/**
 * The person's emojis on their way to the core: each shows at once and goes back if its save fails. A message's saves go
 * one after the other, so the last press is the one kept however fast they come.
 */
export function createEmojiSaves({ changed, saved, failed }: EmojiSavesOptions) {
  const wanted = new Map<string, string>();
  const saving = new Set<string>();
  const tell = () => changed(new Map(wanted));

  async function give(messageId: string, emoji: string, save: (emoji: string) => Promise<MessageEmojis>) {
    wanted.set(messageId, emoji);
    tell();
    if (saving.has(messageId)) return;
    saving.add(messageId);
    while (wanted.has(messageId)) {
      const now = wanted.get(messageId)!;
      let after: () => void;
      try {
        const emojis = await save(now);
        after = () => saved(messageId, emojis);
      } catch (error) {
        after = () => failed(error);
      }
      // Pressed again meanwhile: only the newest one counts
      if (wanted.get(messageId) !== now) continue;
      after();
      wanted.delete(messageId);
      tell();
    }
    saving.delete(messageId);
  }

  return { give };
}
