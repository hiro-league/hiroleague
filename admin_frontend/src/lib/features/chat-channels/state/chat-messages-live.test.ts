import { describe, expect, it } from 'vitest';
import type { ChatHistoryMessage } from '$lib/api/chat-channels';
import { AWAITING_CARD_K, BACKOFF_STEPS_MS, POLL_INTERVAL_MS, WATCH_BREAK_MS } from './chat-channels-poll-config';
import {
  agentVoiceGeneratingId,
  answeredBy,
  answeredByEmoji,
  answersOneOf,
  awaitingCardPks,
  beingTranscribed,
  messageHasAudio,
  messageHasText,
  optimisticIsSuperseded,
  pollIntervalForStreak,
  tryingAgain,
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

describe('tryingAgain', () => {
  const at = (id: string, step: string | null) => message({ id, metadata: { agent: { current_step: step } } });

  it('is true only while the awaited message is being tried again', () => {
    const messages = [at('old', 'trying_again'), at('ask', 'thinking')];
    expect(tryingAgain(messages, 'ask')).toBe(false);
    expect(tryingAgain(messages, null)).toBe(false);
    expect(tryingAgain([...messages, at('now', 'trying_again')], 'now')).toBe(true);
    expect(tryingAgain([message({ id: 'now' })], 'now')).toBe(false);
  });
});

describe('awaitingCardPks', () => {
  const now = Date.parse('2026-12-23T10:00:00.000Z');
  const until = (at: string) => ({ link_card_until: at });

  it('names the messages whose card may still come, the newest first', () => {
    const messages = [
      message({ message_pk: 1, metadata: until('2026-12-23T09:59:59.000Z') }),
      message({ message_pk: 2, metadata: until('2026-12-23T10:00:30.000Z') }),
      message({ message_pk: 3 }),
      message({ message_pk: 4, metadata: until('2026-12-23T10:00:40.000Z') }),
      message({ message_pk: -5, metadata: until('2026-12-23T10:00:40.000Z') }),
      message({ message_pk: 6, metadata: until('not a time') })
    ];
    expect(awaitingCardPks(messages, now)).toEqual([4, 2]);
  });

  it('names no more than the server reads at once', () => {
    const many = Array.from({ length: 30 }, (_, i) =>
      message({ message_pk: i + 1, metadata: until('2026-12-23T10:00:30.000Z') })
    );
    expect(awaitingCardPks(many, now)).toHaveLength(AWAITING_CARD_K);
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

  it('shows no voice being made for a reply that goes with none', () => {
    const row = (speaks: boolean) => [{ ...reply('r', 'ask', [textContent]), metadata: { in_reply_to: 'ask', agent: { speaks } } }];
    expect(agentVoiceGeneratingId(row(false), new Set(['ask']))).toBeNull();
    expect(agentVoiceGeneratingId(row(true), new Set(['ask']))).toBe('r');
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

describe('beingTranscribed', () => {
  const voice = (agent?: Record<string, unknown>, content: ChatHistoryMessage['content'] = [audioContent]) =>
    message({ id: 'v', content, metadata: agent && { agent } });

  it('is true from the send until its words come', () => {
    expect(beingTranscribed(voice(), 'v')).toBe(true);
    expect(beingTranscribed(voice({ status: 'processing', current_step: 'received' }), 'v')).toBe(true);
    expect(beingTranscribed(voice({ status: 'processing', current_step: 'transcribed' }, [textContent, audioContent]), 'v')).toBe(false);
  });

  it('follows one that came by another channel, once the core works on it', () => {
    expect(beingTranscribed(voice(), null)).toBe(false);
    expect(beingTranscribed(voice({ status: 'processing', current_step: 'received' }), null)).toBe(true);
  });

  it('stops when it could not be written down', () => {
    expect(beingTranscribed(voice({ status: 'processing', current_step: 'error' }), 'v')).toBe(false);
    expect(beingTranscribed(voice({ status: 'failed', current_step: null }), 'v')).toBe(false);
  });

  it('is never for a typed message, nor one of Hiro\'s', () => {
    expect(beingTranscribed(message({ id: 'v' }), 'v')).toBe(false);
    expect(beingTranscribed(message({ id: 'v', sender_type: 'agent', content: [audioContent] }), 'v')).toBe(false);
  });
});

describe('agentVoiceGeneratingId when the voice never comes', () => {
  it('stops once the turn is over', () => {
    const reply = (status: string) =>
      message({ id: 'r', sender_type: 'agent', content: [textContent], metadata: { in_reply_to: 'ask', agent: { status } } });
    expect(agentVoiceGeneratingId([reply('processing')], new Set(['ask']))).toBe('r');
    expect(agentVoiceGeneratingId([reply('completed')], new Set(['ask']))).toBe(null);
    expect(agentVoiceGeneratingId([reply('failed')], new Set(['ask']))).toBe(null);
  });
});

describe('answeredByEmoji', () => {
  const asked = (status: string, emojis?: { person?: string; hiro?: string }) =>
    message({ id: 'ask', metadata: { agent: { status }, emojis } });

  it('ends the wait once the turn is over with an emoji alone', () => {
    expect(answeredByEmoji(asked('completed', { hiro: '😂' }), 'ask')).toBe(true);
  });

  it('waits on while the reply is still being written after the emoji', () => {
    expect(answeredByEmoji(asked('processing', { hiro: '😂' }), 'ask')).toBe(false);
  });

  it("is neither the person's own emoji nor another message's", () => {
    expect(answeredByEmoji(asked('completed', { person: '👍' }), 'ask')).toBe(false);
    expect(answeredByEmoji(asked('completed', { hiro: '😂' }), 'other')).toBe(false);
    expect(answeredByEmoji(asked('completed', { hiro: '😂' }), null)).toBe(false);
  });
});
