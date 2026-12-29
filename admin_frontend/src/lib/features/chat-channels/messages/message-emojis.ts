/** The emojis given to a message, one by its person and one by Hiro. Pure, tested in message-emojis.test.ts. */
import type { ChatHistoryMessage, MessageEmojis } from '$lib/api/chat-channels';

/** The ones a press away; the picker has the rest. */
export const COMMON_EMOJIS = [
  { emoji: '👍', name: 'Thumbs up' },
  { emoji: '❤️', name: 'Heart' },
  { emoji: '😂', name: 'Laughing' },
  { emoji: '😮', name: 'Surprised' },
  { emoji: '😢', name: 'Sad' },
  { emoji: '🙏', name: 'Thanks' },
  { emoji: '🎉', name: 'Celebrate' }
] as const;

/** The same emoji, whether or not it asks for its coloured drawing ("❤" and "❤️"). */
export const sameEmoji = (a: string, b: string) => a.replaceAll('\ufe0f', '') === b.replaceAll('\ufe0f', '');

/** A message's emojis; `given` is the person's own still being saved ('' takes it off), over what the row has. */
export function emojisOf(message: ChatHistoryMessage, given?: string): MessageEmojis {
  const { person, hiro } = message.metadata?.emojis ?? {};
  const own = given ?? person;
  return { ...(own ? { person: own } : {}), ...(hiro ? { hiro } : {}) };
}

/** What a press on an emoji asks for: it, or none when it is the one already given. */
export const pressed = (emoji: string, own: string | undefined) => (own && sameEmoji(own, emoji) ? '' : emoji);

/** The choices of the small row: the common ones, and the one given when it came from the picker, so it can be taken
 *  off there too. */
export function emojiChoices(own: string | undefined): { emoji: string; name: string }[] {
  const common = [...COMMON_EMOJIS];
  return own && !common.some((c) => sameEmoji(c.emoji, own)) ? [...common, { emoji: own, name: own }] : common;
}
