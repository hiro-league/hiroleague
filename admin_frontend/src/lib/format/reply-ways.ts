// How Hiro replies, and what its voice does with an emoji, in the words every page picks them by.
import type { VoicePreferences } from '$lib/api/generated/preferences.generated';

export type ReplyWay = VoicePreferences['replies_with'];
export type EmojiWay = VoicePreferences['emoji'];

export const REPLY_WAY_LABELS: Record<ReplyWay, string> = {
  same: 'Same as the message',
  text: 'Text',
  voice: 'Voice',
  both: 'Text and voice',
  random: 'Text or voice, at random'
};

export const EMOJI_WAY_LABELS: Record<EmojiWay, string> = {
  silent: 'Silent',
  laugh: 'One laugh',
  written: 'As written'
};

const options = (labels: Record<string, string>) => Object.entries(labels).map(([value, label]) => ({ value, label }));

export const EMOJI_WAY_OPTIONS = options(EMOJI_WAY_LABELS);

/** A person's choices: the house's own way first (""), named when it is known. */
export function personReplyOptions(house?: ReplyWay) {
  return [{ value: '', label: house ? `As the house: ${REPLY_WAY_LABELS[house]}` : 'As the house' }, ...options(REPLY_WAY_LABELS)];
}
