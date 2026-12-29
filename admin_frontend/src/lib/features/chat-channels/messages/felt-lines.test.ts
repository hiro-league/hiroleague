import { describe, expect, it } from 'vitest';
import type { ChatHistoryMessage } from '$lib/api/chat-channels';
import { feltLines } from './felt-lines';

const message = (sender_type: string, metadata: Record<string, unknown>): ChatHistoryMessage => ({
  id: 'm',
  message_pk: 1,
  channel_id: 1,
  sender_type,
  sender_id: 'x',
  created_at: '2026-12-18T14:44:00Z',
  content: [{ content_type: 'text', body: 'hi' }],
  metadata
});
/** Each part as it reads: "Curious 31%". */
const read = (m: ChatHistoryMessage) => feltLines(m).map((l) => `${l.value}${l.strength && ` ${l.strength}`}`);

describe('the feelings under a message', () => {
  it("names Hiro's reaction with its strength, and its action", () => {
    const m = message('user', { reaction: { feeling: 'amused', strength: 0.66, probability: 0.41, action: { name: 'laughing' } } });
    expect(read(m)).toEqual(['Amused 66%', 'Laughing']);
    expect(feltLines(m).map((l) => l.title)).toEqual(['Reaction, 41% sure', 'Action, before the reply']);
  });

  it("names the reply's feeling, sign and action, and when the action plays on hover", () => {
    const expression = { feeling: 'affectionate', strength: 0.43, strip: 'haha', action: { name: 'falls-asleep', when: 'after' } };
    const m = message('agent', { expression });
    expect(read(m)).toEqual(['Affectionate 43%', 'Ha ha', 'Falling asleep']);
    expect(feltLines(m).map((l) => l.title)).toEqual(['Feeling', 'Sign', 'Action, after the words']);
  });

  it('leaves out a part that did not show', () => {
    const noAction = message('user', {
      reaction: { feeling: 'curious', strength: 0.31 },
      not_shown: { action: { why: 'none' } }
    });
    expect(read(noAction)).toEqual(['Curious 31%']);
    const noFeeling = message('user', {
      reaction: { action: { name: 'falls-asleep' }, by: 'model' },
      not_shown: { feeling: { why: 'unsure', name: 'happy', chance: 0.19 } }
    });
    expect(read(noFeeling)).toEqual(['Falling asleep']);
  });

  it('says nothing when nothing showed, or the core kept nothing about it', () => {
    const off = { why: 'off' };
    expect(feltLines(message('agent', { not_shown: { feeling: off, strip: off, action: off } }))).toEqual([]);
    expect(feltLines(message('agent', {}))).toEqual([]);
    expect(feltLines(message('user', { agent: {} }))).toEqual([]);
  });
});
