import { describe, expect, it } from 'vitest';
import type { ChatHistoryMessage } from '$lib/api/chat-channels';
import { BACKOFF_STEPS_MS, POLL_INTERVAL_MS, WATCH_BREAK_MS } from './chat-channels-poll-config';
import {
  agentVoiceGeneratingId,
  answeredBy,
  answersOneOf,
  messageHasAudio,
  messageHasText,
  optimisticIsSuperseded,
  pollIntervalForStreak,
  voicesStillPending,
  watchBroke
} from './chat-messages-live';

function message(overrides: Partial<ChatHistoryMessage>): ChatHistoryMessage {
  return {
    id: 'ext-1',
    message_pk: 1,
    channel_id: 1,
    sender_type: 'user',
    sender_id: 'admin',
    created_at: '2026-05-11T00:00:00.000Z',
    content: [{ content_type: 'text', body: 'hello' }],
    ...overrides
  };
}

const audioContent = { content_type: 'audio' as const, body: 'message_attachment:a:0' };
const textContent = { content_type: 'text' as const, body: 'hi there' };

describe('pollIntervalForStreak', () => {
  it('uses the base interval when there is no error streak', () => {
    expect(pollIntervalForStreak(0)).toBe(POLL_INTERVAL_MS);
    expect(pollIntervalForStreak(-3)).toBe(POLL_INTERVAL_MS);
  });

  it('escalates through the backoff steps with the streak', () => {
    expect(pollIntervalForStreak(1)).toBe(BACKOFF_STEPS_MS[0]);
    expect(pollIntervalForStreak(2)).toBe(BACKOFF_STEPS_MS[1]);
    expect(pollIntervalForStreak(3)).toBe(BACKOFF_STEPS_MS[2]);
    expect(pollIntervalForStreak(4)).toBe(BACKOFF_STEPS_MS[3]);
  });

  it('clamps to the last step beyond the configured streak length', () => {
    expect(pollIntervalForStreak(99)).toBe(BACKOFF_STEPS_MS[BACKOFF_STEPS_MS.length - 1]);
  });
});

describe('watchBroke', () => {
  it('holds through the usual polls and two failed ones in a row', () => {
    expect(watchBroke(1_000, 1_000 + POLL_INTERVAL_MS)).toBe(false);
    expect(watchBroke(1_000, 1_000 + POLL_INTERVAL_MS + BACKOFF_STEPS_MS[0] + BACKOFF_STEPS_MS[1])).toBe(false);
  });

  it('breaks after a longer failure or a sleep, and before the first read', () => {
    expect(watchBroke(1_000, 1_000 + WATCH_BREAK_MS + 1)).toBe(true);
    expect(watchBroke(null, 1_000)).toBe(true);
  });
});

describe('message content predicates', () => {
  it('detects audio content', () => {
    expect(messageHasAudio(message({ content: [audioContent] }))).toBe(true);
    expect(messageHasAudio(message({ content: [textContent] }))).toBe(false);
  });

  it('treats whitespace-only text as no text', () => {
    expect(messageHasText(message({ content: [textContent] }))).toBe(true);
    expect(messageHasText(message({ content: [{ content_type: 'text', body: '   ' }] }))).toBe(
      false
    );
    expect(messageHasText(message({ content: [audioContent] }))).toBe(false);
  });
});

function reply(id: string, to: string | undefined, content: ChatHistoryMessage['content']): ChatHistoryMessage {
  return message({ id, sender_type: 'agent', content, metadata: to ? { in_reply_to: to } : {} });
}

describe('answeredBy', () => {
  it('names the message a reply answers', () => {
    expect(answeredBy(reply('r', 'ask', [textContent]))).toBe('ask');
    expect(answersOneOf(reply('r', 'ask', [textContent]), new Set(['ask']))).toBe(true);
    expect(answersOneOf(reply('r', 'from-whatsapp', [textContent]), new Set(['ask']))).toBe(false);
  });

  it("is null for a person's message and for one Hiro sent by itself", () => {
    expect(answeredBy(message({ metadata: { in_reply_to: 'ask' } }))).toBeNull();
    expect(answeredBy(reply('r', undefined, [textContent]))).toBeNull();
  });
});

describe('voicesStillPending', () => {
  const pending = new Set(['ask']);

  it('ends when the reply to the message has its voice', () => {
    expect([...voicesStillPending(pending, [reply('r', 'ask', [textContent, audioContent])])]).toEqual([]);
  });

  it("goes on through its words alone, and another message's voice", () => {
    const others = [reply('r', 'ask', [textContent]), reply('w', 'from-whatsapp', [textContent, audioContent])];
    expect(voicesStillPending(pending, others)).toBe(pending);
  });
});

describe('agentVoiceGeneratingId', () => {
  it('returns null when nothing is pending', () => {
    expect(agentVoiceGeneratingId([reply('r', 'ask', [textContent])], new Set())).toBeNull();
  });

  it('returns the newest reply waiting for its voice, never one to another message', () => {
    const rows = [reply('a', 'ask-1', [textContent]), reply('b', 'ask-2', [textContent]), reply('w', 'from-whatsapp', [textContent])];
    expect(agentVoiceGeneratingId(rows, new Set(['ask-1', 'ask-2']))).toBe('b');
  });

  it('skips a reply that has its voice', () => {
    expect(agentVoiceGeneratingId([reply('r', 'ask', [textContent, audioContent])], new Set(['ask']))).toBeNull();
  });
});

describe('optimisticIsSuperseded', () => {
  it('is true when a persisted row shares the optimistic external id', () => {
    const persisted = message({ id: 'echo', message_pk: 12 });
    const optimistic = message({ id: 'echo', message_pk: -1 });
    expect(optimisticIsSuperseded([persisted], optimistic)).toBe(true);
  });

  it('is false for a not-yet-persisted optimistic row', () => {
    const optimistic = message({ id: 'echo', message_pk: -1 });
    expect(optimisticIsSuperseded([], optimistic)).toBe(false);
  });

  it('is false for a positive-pk (already persisted) candidate', () => {
    const persisted = message({ id: 'echo', message_pk: 5 });
    expect(optimisticIsSuperseded([persisted], message({ id: 'echo', message_pk: 6 }))).toBe(false);
  });
});
