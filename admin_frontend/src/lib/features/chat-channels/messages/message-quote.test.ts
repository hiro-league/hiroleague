import { describe, expect, it } from 'vitest';
import type { ChatHistoryMessage } from '$lib/api/chat-channels';
import { quoteOf, quotedBy, quoteWords } from './message-quote';

const message = (over: Partial<ChatHistoryMessage>): ChatHistoryMessage => ({
  id: 'm',
  message_pk: 1,
  channel_id: 1,
  sender_type: 'user',
  sender_id: 'admin',
  created_at: '2026-05-11T00:00:00.000Z',
  content: [{ content_type: 'text', body: 'hello' }],
  ...over
});

describe('quoteWords', () => {
  it("reads Hiro's words without markdown's marks, on one line", () => {
    expect(quoteWords('## Plan\n\n**Bread** first:\n- flour\n- `salt`\n\n[the recipe](https://a.b/c)', 'hiro')).toBe(
      'Plan Bread first: flour salt the recipe'
    );
  });

  it("keeps a person's words as typed", () => {
    expect(quoteWords('2 * 3 * 4\n_ok_', 'person')).toBe('2 * 3 * 4 _ok_');
  });

  it('cuts long words, never inside an emoji', () => {
    const cut = quoteWords('😀'.repeat(300), 'person');
    expect([...cut]).toHaveLength(201);
    expect(cut.endsWith('😀…')).toBe(true);
  });
});

describe('quoteOf', () => {
  it('says whose it is', () => {
    expect(quoteOf(message({}))).toEqual({ id: 'm', by: 'person', words: 'hello' });
    expect(quoteOf(message({ sender_type: 'agent' })).by).toBe('hiro');
  });

  it('names a voice message with no words', () => {
    expect(quoteOf(message({ content: [{ content_type: 'audio', body: 'x' }] })).words).toBe('Voice message');
  });
});

describe('quotedBy', () => {
  it('reads what the core keeps on the row', () => {
    const to = { id: 'q', by: 'hiro' as const, words: '**Yes**, at five' };
    expect(quotedBy(message({ metadata: { reply_to: to } }))).toEqual({ id: 'q', by: 'hiro', words: 'Yes, at five' });
  });

  it('is nothing for a message that quotes none', () => {
    expect(quotedBy(message({}))).toBeNull();
    expect(quotedBy(message({ metadata: { reply_to: undefined } }))).toBeNull();
  });
});
