import { describe, expect, it, vi } from 'vitest';
import type { MessageEmojis } from '$lib/api/chat-channels';
import { createEmojiSaves } from './emoji-saves';

function setUp() {
  let pending: ReadonlyMap<string, string> = new Map();
  const saved = vi.fn();
  const failed = vi.fn();
  const saves = createEmojiSaves({ changed: (now) => (pending = now), saved, failed });
  return { saves, saved, failed, pending: () => pending };
}

const later = () => {
  const { promise, resolve, reject } = Promise.withResolvers<MessageEmojis>();
  return { promise, resolve, reject };
};

describe('createEmojiSaves', () => {
  it('shows an emoji at once, then leaves it to the row', async () => {
    const t = setUp();
    const answer = later();
    const done = t.saves.give('m', '❤️', () => answer.promise);
    expect(t.pending().get('m')).toBe('❤️');
    answer.resolve({ person: '❤️' });
    await done;
    expect(t.saved).toHaveBeenCalledWith('m', { person: '❤️' });
    expect(t.pending().has('m')).toBe(false);
  });

  it('goes back and says so when the save fails', async () => {
    const t = setUp();
    await t.saves.give('m', '❤️', () => Promise.reject(new Error('no answer')));
    expect(t.pending().has('m')).toBe(false);
    expect(t.saved).not.toHaveBeenCalled();
    expect(t.failed).toHaveBeenCalledOnce();
  });

  it('keeps the last press, saved after the one before it', async () => {
    const t = setUp();
    const first = later();
    const save = vi.fn((emoji: string) => (emoji === '❤️' ? first.promise : Promise.resolve({ person: emoji })));
    const done = t.saves.give('m', '❤️', save);
    void t.saves.give('m', '😂', save);
    expect(t.pending().get('m')).toBe('😂');
    expect(save).toHaveBeenCalledTimes(1);
    // The first one's failure is no news: another is wanted now
    first.reject(new Error('no answer'));
    await done;
    expect(save.mock.calls.map(([e]) => e)).toEqual(['❤️', '😂']);
    expect(t.saved).toHaveBeenCalledExactlyOnceWith('m', { person: '😂' });
    expect(t.failed).not.toHaveBeenCalled();
  });

  it('saves two messages side by side', async () => {
    const t = setUp();
    const slow = later();
    void t.saves.give('a', '👍', () => slow.promise);
    await t.saves.give('b', '🎉', () => Promise.resolve({ person: '🎉' }));
    expect([...t.pending().keys()]).toEqual(['a']);
  });
});
