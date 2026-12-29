import { describe, expect, it } from 'vitest';
import type { ReplyTo } from '$lib/api/chat-channels';
import { withoutReply, withReply } from './pending-replies';

const to = (id: string): ReplyTo => ({ id, by: 'hiro', words: id });

describe('pending replies', () => {
  it('belong to their chat', () => {
    const both = withReply(withReply({}, '1', to('a')), '2', to('b'));
    expect(withoutReply(both, '1')).toEqual({ '2': to('b') });
    expect(withoutReply(both, '3')).toBe(both);
  });

  it('go once sent, but not one picked while the first was going', () => {
    const first = to('a');
    const one = withReply({}, '1', first);
    expect(withoutReply(one, '1', first)).toEqual({});
    const next = withReply(one, '1', to('b'));
    expect(withoutReply(next, '1', first)).toBe(next);
  });
});
