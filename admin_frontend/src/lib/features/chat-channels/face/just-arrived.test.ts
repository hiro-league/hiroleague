import { describe, expect, it } from 'vitest';
import type { ChatHistoryMessage } from '$lib/api/chat-channels';
import { justArrived, NOTHING_SEEN, type ChatNow, type Seen } from './just-arrived';

function message(id: string, sender_type: 'user' | 'agent', metadata?: Record<string, unknown>): ChatHistoryMessage {
  return {
    id,
    message_pk: 1,
    channel_id: 1,
    sender_type,
    sender_id: sender_type === 'user' ? 'admin' : 'server',
    created_at: '2026-12-19T00:00:00.000Z',
    content: [{ content_type: 'text', body: id }],
    metadata
  };
}

const ask = message('ask', 'user');
const asked = message('ask', 'user', { reaction: { feeling: 'happy' } });
const old = message('old', 'agent');
const fresh = message('fresh', 'agent');

/** The chat at each moment in turn: what it spoke (replies) and showed (reactions), by id. */
function follow(...moments: [ChatNow['watch'], ChatHistoryMessage[], string?][]) {
  let seen: Seen = NOTHING_SEEN;
  const spoken: string[] = [];
  const reacted: string[] = [];
  for (const [watch, messages, channel = '1'] of moments) {
    const now = justArrived(seen, { channel, watch, messages });
    seen = now.seen;
    if (now.reply) spoken.push(now.reply.id);
    if (now.reaction) reacted.push(now.reaction.id);
  }
  return { spoken, reacted };
}

describe('justArrived: a reply', () => {
  it('speaks when it arrives while the chat is watched, once', () => {
    expect(follow([1, [old]], [1, [old, ask]], [1, [old, ask, fresh]], [1, [old, ask, fresh]]).spoken).toEqual(['fresh']);
  });

  it('speaks as the first one of an empty chat', () => {
    expect(follow([1, []], [1, [ask]], [1, [ask, fresh]]).spoken).toEqual(['fresh']);
  });

  it('is quiet when the chat opens on it', () => {
    expect(follow([null, []], [1, [old]]).spoken).toEqual([]);
  });

  it('is quiet when it came before the chat was first opened, the admin already open', () => {
    // The admin loads the history at its start with no chat on screen; opening Messages loads it again
    expect(follow([null, [old]], [null, []], [2, [old, fresh]]).spoken).toEqual([]);
  });

  it('is quiet when it came while the chat was closed or the browser tab hidden', () => {
    // Closed: no stretch. Back: the first poll brings the reply, then the new stretch starts
    expect(follow([1, [old]], [null, [old]], [null, [old, fresh]], [2, [old, fresh]]).spoken).toEqual([]);
  });

  it('is quiet when a refresh, or a poll after a break, brings it', () => {
    expect(follow([1, [old]], [2, [old, fresh]]).spoken).toEqual([]);
  });

  it('is quiet when another channel opens on it', () => {
    expect(follow([1, [old], '1'], [1, [fresh], '2']).spoken).toEqual([]);
  });

  it('speaks once the chat is watched again', () => {
    const next = message('next', 'agent');
    expect(follow([1, [old]], [null, [old, fresh]], [2, [old, fresh]], [2, [old, fresh, next]]).spoken).toEqual(['next']);
  });
});

describe('justArrived: a reaction', () => {
  it('shows when it lands while the chat is watched, once', () => {
    expect(follow([1, [old]], [1, [old, ask]], [1, [old, asked]], [1, [old, asked]]).reacted).toEqual(['ask']);
  });

  it('is quiet when it was there already, or landed while away', () => {
    expect(follow([1, [old, asked]], [1, [old, asked]]).reacted).toEqual([]);
    expect(follow([1, [old, ask]], [null, [old, asked]], [2, [old, asked]]).reacted).toEqual([]);
  });

  it('shows when the person left and came back before it landed', () => {
    expect(follow([1, [old, ask]], [null, [old, ask]], [2, [old, ask]], [2, [old, asked]]).reacted).toEqual(['ask']);
  });

  it('is quiet once a reply came after it', () => {
    expect(follow([1, [ask]], [1, [asked, fresh]])).toEqual({ spoken: ['fresh'], reacted: [] });
  });
});
