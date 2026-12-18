import { describe, expect, it } from 'vitest';
import type { ChatHistoryMessage } from '$lib/api/chat-channels';
import { feltLines, reasonWords } from './felt-lines';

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
/** Each line as it reads: "Title: value · detail", or "Title: None (reason)". */
const read = (m: ChatHistoryMessage) =>
  feltLines(m).map((l) => `${l.label}: ${l.value}${l.detail ? (l.value === 'None' ? ` (${l.detail})` : ` · ${l.detail}`) : ''}`);

describe('the words under a message', () => {
  it("says Hiro's reaction under the person's message, its action before the reply", () => {
    const reaction = { feeling: 'amused', strength: 0.66, probability: 0.41, action: { name: 'laughing' } };
    expect(read(message('user', { reaction }))).toEqual(['Reaction: Amused · 66% strong', 'Action before the reply: Laughing']);
    expect(feltLines(message('user', { reaction }))[0].title).toBe('41% sure');
  });

  it("says the reply's feeling, sign and action, and when the action plays", () => {
    const expression = { feeling: 'affectionate', strength: 0.43, strip: 'haha', action: { name: 'falls-asleep', when: 'after' } };
    expect(read(message('agent', { expression }))).toEqual([
      'Feeling: Affectionate · 43% strong',
      'Sign: Ha ha',
      'Action: Falling asleep · after the words'
    ]);
  });

  it('says why each part that did not show did not, beside the ones that did', () => {
    const m = message('agent', {
      expression: { feeling: 'proud', strength: 0.81, action: { name: 'singing', when: 'during' } },
      not_shown: { strip: { why: 'action_has_one' } }
    });
    expect(read(m)).toEqual(['Feeling: Proud · 81% strong', 'Sign: None (comes with the action)', 'Action: Singing · during the words']);
    const unsure = message('user', {
      reaction: { action: { name: 'falls-asleep' }, by: 'model' },
      not_shown: { feeling: { why: 'unsure', name: 'happy', chance: 0.19 } }
    });
    expect(read(unsure)).toEqual(['Reaction: None (happy, only 19% sure)', 'Action before the reply: Falling asleep']);
  });

  it('is one line when nothing showed for one reason', () => {
    const off = { why: 'off' };
    expect(read(message('user', { not_shown: { feeling: off, action: off } }))).toEqual(['Reaction and action: None (switched off)']);
    expect(read(message('agent', { not_shown: { feeling: off, strip: off, action: off } }))).toEqual([
      'Feeling, sign and action: None (switched off)'
    ]);
    expect(read(message('agent', { not_shown: { feeling: off, strip: off, action: { why: 'none' } } }))).toHaveLength(3);
  });

  it('says nothing for a message the core kept nothing about', () => {
    expect(feltLines(message('agent', {}))).toEqual([]);
    expect(feltLines(message('user', { agent: {} }))).toEqual([]);
  });

  // Every reason the core keeps (domain/expression.py, WHY_...)
  it.each([
    [{ why: 'off' }, 'switched off'],
    [{ why: 'character_off' }, "this character's feelings are off"],
    [{ why: 'unsure', name: 'laughing', chance: 0.15 }, 'laughing, only 15% sure'],
    [{ why: 'lately' }, 'one showed lately'],
    [{ why: 'lately', name: 'haha' }, 'ha ha left out, one showed lately'],
    [{ why: 'action_has_one' }, 'comes with the action'],
    [{ why: 'no_feeling' }, 'no feeling to go with'],
    [{ why: 'none' }, 'model chose none'],
    [{ why: 'mind_none' }, 'Hiro named none'],
    [{ why: 'refused' }, 'model gave no answer'],
    [{ why: 'time', limit_s: 3 }, 'no answer within 3 s'],
    [{ why: 'limit' }, 'AI limit reached'],
    [{ why: 'no_profile' }, 'no decision profile set'],
    [{ why: 'failed' }, "model couldn't answer"],
    [{ why: 'no_words' }, 'no words to read'],
    [{ why: 'plain' }, "not in Hiro's own words"],
    [{ why: 'late', name: 'grateful' }, 'grateful, too late to show']
  ])('words %o', (reason, words) => {
    expect(reasonWords(reason)).toBe(words);
  });
});
