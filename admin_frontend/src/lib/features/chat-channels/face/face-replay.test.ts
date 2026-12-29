import { describe, expect, it } from 'vitest';
import type { ChatHistoryMessage } from '$lib/api/chat-channels';
import { faceDock } from './face-dock.svelte';
import { faceReplay, reactionBefore } from './face-replay.svelte';

const row = (id: string, sender_type: 'user' | 'agent', metadata?: Record<string, unknown>): ChatHistoryMessage => ({
  id,
  message_pk: 1,
  channel_id: 1,
  sender_type,
  sender_id: sender_type,
  created_at: '2026-12-19T00:00:00.000Z',
  content: [{ content_type: 'text', body: id }],
  metadata
});

describe('reactionBefore', () => {
  const ask = row('ask', 'user', { reaction: { feeling: 'happy', strength: 0.5, action: { name: 'laughing' } } });
  const of = (m: ChatHistoryMessage) => reactionBefore(m, [ask, m], ['happy'], ['laughing']);

  it('is the reaction kept on the message it answers', () => {
    const { feeling, action } = of(row('answer', 'agent', { in_reply_to: 'ask' }));
    expect(feeling).toEqual({ name: 'happy', strength: 0.5 });
    expect(action?.name).toBe('laughing');
  });

  it('is nothing for a message Hiro sent by itself, or one whose question is not shown', () => {
    const nothing = { feeling: null, action: null };
    expect(of(row('own', 'agent'))).toEqual(nothing);
    expect(of(row('late', 'agent', { in_reply_to: 'gone' }))).toEqual(nothing);
  });
});

describe('faceReplay', () => {
  it('plays a message, stops the one playing, and brings a small face out', () => {
    faceDock.makeSmall();
    faceReplay.toggle('a');
    expect(faceReplay.asked).toEqual({ id: 'a' });
    expect(faceDock.mode).toBe('dock');
    faceReplay.playing = 'a';
    faceReplay.toggle('b');
    expect(faceReplay.asked).toEqual({ id: 'b' });
    faceReplay.toggle('a');
    expect(faceReplay.asked).toEqual({ id: null });
  });

  it('leaves a floating face where it is', () => {
    faceDock.undock();
    faceReplay.toggle('c');
    expect(faceDock.mode).toBe('float');
  });
});
