import { describe, expect, it } from 'vitest';
import type { ChatHistoryMessage, MessageEmojis } from '$lib/api/chat-channels';
import { COMMON_EMOJIS, emojiChoices, emojisOf, pressed } from './message-emojis';

const row = (emojis?: MessageEmojis) => ({ metadata: emojis && { emojis } }) as ChatHistoryMessage;

describe('emojisOf', () => {
  it("shows the row's, each only when there is one", () => {
    expect(emojisOf(row())).toEqual({});
    expect(emojisOf(row({ hiro: '😂' }))).toEqual({ hiro: '😂' });
  });

  it("shows the person's own while it is saved, or taken off, and leaves Hiro's", () => {
    expect(emojisOf(row({ person: '👍', hiro: '😂' }), '❤️')).toEqual({ person: '❤️', hiro: '😂' });
    expect(emojisOf(row({ person: '👍', hiro: '😂' }), '')).toEqual({ hiro: '😂' });
  });
});

describe('pressed', () => {
  it('takes off the one already given, however it is written', () => {
    expect(pressed('❤️', undefined)).toBe('❤️');
    expect(pressed('😂', '❤️')).toBe('😂');
    expect(pressed('❤️', '❤️')).toBe('');
    expect(pressed('❤️', '❤')).toBe('');
  });
});

describe('emojiChoices', () => {
  it('adds the one given when it came from the picker', () => {
    expect(emojiChoices(undefined)).toHaveLength(COMMON_EMOJIS.length);
    expect(emojiChoices('❤')).toHaveLength(COMMON_EMOJIS.length);
    expect(emojiChoices('🥐').at(-1)?.emoji).toBe('🥐');
  });
});
