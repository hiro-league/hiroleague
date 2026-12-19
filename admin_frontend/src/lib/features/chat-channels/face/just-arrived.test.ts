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

const reaction = { reaction: { feeling: 'happy' } };
// Sent from this page, its reaction landed, and its reply
const ask = message('ask', 'user');
const asked = message('ask', 'user', reaction);
const answer = message('answer', 'agent', { in_reply_to: 'ask' });
// Sent from WhatsApp, and its reply
const wa = message('wa', 'user');
const waReacted = message('wa', 'user', reaction);
const waAnswer = message('wa-answer', 'agent', { in_reply_to: 'wa' });
// Hiro's own start
const own = message('own', 'agent');

/** The chat at each moment in turn: what it spoke (replies) and showed (reactions), by id. `ask` is this page's from
 *  the start: what counts is what the page shows at each moment. */
function follow(...moments: [ChatNow['watch'], ChatHistoryMessage[], string?][]) {
  let seen: Seen = NOTHING_SEEN;
  const spoken: string[] = [];
  const reacted: string[] = [];
  for (const [watch, messages, channel = '1'] of moments) {
    const now = justArrived(seen, { channel, watch, sentHere: new Set(['ask', 'ask-2']), messages });
    seen = now.seen;
    if (now.reply) spoken.push(now.reply.id);
    if (now.reaction) reacted.push(now.reaction.id);
  }
  return { spoken, reacted };
}

describe('justArrived: a reply to a message sent from this page', () => {
  it('speaks when it arrives, once', () => {
    expect(follow([1, []], [1, [ask]], [1, [ask, answer]], [1, [ask, answer]]).spoken).toEqual(['answer']);
  });

  it('speaks once when its voice lands later (the same reply, said when its voice comes)', () => {
    const voiced = { ...answer, content: [...answer.content, { content_type: 'audio' as const, body: 'clip' }] };
    expect(follow([1, [ask]], [1, [ask, answer]], [1, [ask, voiced]]).spoken).toEqual(['answer']);
  });

  it('speaks when a WhatsApp reply landed before it, or in the same poll', () => {
    expect(follow([1, [wa, ask]], [1, [wa, ask, waAnswer]], [1, [wa, ask, waAnswer, answer]]).spoken).toEqual(['answer']);
    expect(follow([1, [wa, ask]], [1, [wa, ask, answer, waAnswer]]).spoken).toEqual(['answer']);
  });

  it('speaks each reply, one after the other', () => {
    const ask2 = message('ask-2', 'user');
    const answer2 = message('answer-2', 'agent', { in_reply_to: 'ask-2' });
    const rows = [ask, ask2, answer];
    expect(follow([1, [ask, ask2]], [1, rows], [1, [...rows, answer2]]).spoken).toEqual(['answer', 'answer-2']);
  });

  it('is quiet when the person left after sending and it came meanwhile', () => {
    // Closed or hidden: no stretch. Back: the first poll brings the reply, then the new stretch starts
    expect(follow([1, [ask]], [null, [ask]], [null, [ask, answer]], [2, [ask, answer]]).spoken).toEqual([]);
  });

  it('speaks when the person left and came back before it came', () => {
    expect(follow([1, [ask]], [null, [ask]], [2, [ask]], [2, [ask, answer]]).spoken).toEqual(['answer']);
  });

  it('is quiet when a refresh, a poll after a break or another channel brings it', () => {
    expect(follow([1, [ask]], [2, [ask, answer]]).spoken).toEqual([]);
    expect(follow([1, [], '1'], [1, [ask, answer], '2']).spoken).toEqual([]);
  });
});

describe('justArrived: everything else is quiet', () => {
  it('a reply on WhatsApp, with the page open', () => {
    expect(follow([1, []], [1, [wa]], [1, [waReacted]], [1, [waReacted, waAnswer]])).toEqual({ spoken: [], reacted: [] });
  });

  it('a message Hiro sends by itself', () => {
    expect(follow([1, [ask, answer]], [1, [ask, answer, own]]).spoken).toEqual([]);
  });

  it('what was there when the chat opened, however late that is', () => {
    expect(follow([null, []], [1, [wa, waAnswer]]).spoken).toEqual([]);
    expect(follow([null, [wa]], [null, []], [2, [wa, waAnswer, own]]).spoken).toEqual([]);
  });
});

describe('justArrived: a reaction to a message sent from this page', () => {
  it('shows when it lands, once', () => {
    expect(follow([1, [ask]], [1, [asked]], [1, [asked]]).reacted).toEqual(['ask']);
  });

  it('shows when a WhatsApp message came after it', () => {
    expect(follow([1, [ask]], [1, [ask, wa]], [1, [asked, wa, waAnswer]]).reacted).toEqual(['ask']);
  });

  it('is quiet when it was there already, or landed while away', () => {
    expect(follow([1, [asked]], [1, [asked]]).reacted).toEqual([]);
    expect(follow([1, [ask]], [null, [asked]], [2, [asked]]).reacted).toEqual([]);
  });

  it('is quiet once its reply came', () => {
    expect(follow([1, [ask]], [1, [asked, answer]])).toEqual({ spoken: ['answer'], reacted: [] });
  });
});
