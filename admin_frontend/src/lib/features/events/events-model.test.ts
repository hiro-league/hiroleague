import { describe, expect, it } from 'vitest';
import type { HubEventData, LookRoundData, WakeUpData } from '$lib/api/mind-events';
import {
  aiWords,
  dayKey,
  filterEvents,
  listRule,
  partCounts,
  shiftDay,
  storyLink,
  toHeldEvent,
  toHubEvent,
  toLookRound,
  toWakeup,
  tookWords,
  touches
} from './events-model';

const step = (part: string, at: string, ms: number | null = 2) => ({ part, at, ms, took_in: [], gave_out: [], ai: null });
const judged = (at: string, verdict: 'pass' | 'wait' | 'drop' = 'pass') => ({ at, verdict, until: '', story_id: '', checks: [] });

/** One event as the core answers it, with what a test changes. */
function data(id: string, at: string, over: Partial<HubEventData> = {}): HubEventData {
  return {
    id,
    at,
    kind: 'due_reminder',
    kind_label: 'Due reminder',
    about: 'Dentist',
    for_whom: 'Michel',
    chosen_by: 'person',
    pressing: 'medium',
    explicit: true,
    wants_wording: true,
    verdict: 'passed',
    rule: 'A moment the person chose',
    words: 'the person chose its moment',
    route: 'delivery',
    outcome: 'Sent to the app, in plain words',
    story_id: `story-${id}`,
    judgements: [judged(at)],
    steps: [step('scheduler', at, null), step('reminders', at), step('hub', at), step('gate', at), step('delivery', at, 1400)],
    ...over
  };
}

const events = [
  data('e1', '2026-12-05T08:00:00.000Z'),
  data('e2', '2026-12-05T08:12:00.000Z', {
    kind: 'person_message',
    kind_label: 'Your message',
    about: '"Remind me to renew my passport"',
    route: 'turn',
    outcome: 'Hiro replied',
    steps: [step('hub', '2026-12-05T08:12:00.000Z'), step('gate', '2026-12-05T08:12:00.000Z'), step('turn', '2026-12-05T08:12:00.000Z')]
  }),
  data('e3', '2026-12-05T13:10:00.000Z', {
    kind: 'reminder_check_in',
    kind_label: 'Reminder check-in',
    chosen_by: 'hiro',
    rule: 'Gap between messages Hiro starts',
    judgements: [judged('2026-12-05T13:10:00.000Z', 'wait'), judged('2026-12-05T13:30:00.000Z')]
  }),
  data('e4', '2026-12-05T23:20:00.000Z', {
    kind: 'reminder_check_in',
    kind_label: 'Reminder check-in',
    verdict: 'held',
    rule: 'Quiet hours',
    route: '',
    outcome: 'Held: quiet hours, until Tomorrow, 7:00 AM',
    steps: [step('reminders', '2026-12-05T23:20:00.000Z'), step('hub', '2026-12-05T23:20:00.000Z'), step('gate', '2026-12-05T23:20:00.000Z')]
  }),
  data('e5', '2026-12-05T16:00:00.000Z', { verdict: 'dropped', rule: 'Still worth sending', route: '', steps: [step('gate', '2026-12-05T16:00:00.000Z')] })
].map(toHubEvent);

const ids = (f: Partial<Parameters<typeof filterEvents>[1]>) =>
  filterEvents(events, { kinds: [], verdicts: [], part: null, query: '', ...f }).map((e) => e.id);

describe('the core’s answers, as the page shows them', () => {
  it('maps an event: its times, who chose its moment, where it went, each step and its AI call', () => {
    const e = toHubEvent(
      data('x', '2026-12-05T09:30:00.000Z', {
        steps: [{ ...step('delivery', '2026-12-05T09:30:01.000Z', 1400), ai: { model: 'openai:gpt', tokens_in: 480, tokens_out: 40, cost: 0.0004, calls: 1 } }]
      })
    );
    expect(e.at).toBe(Date.parse('2026-12-05T09:30:00.000Z'));
    expect([e.chosenBy, e.route, e.kindLabel, e.storyId]).toEqual(['you', 'delivery', 'Due reminder', 'story-x']);
    expect(e.steps[0]).toMatchObject({ part: 'delivery', took: '1.4 s', ai: 'openai:gpt · 520 tokens · $0.00040' });
    expect(events[3].route).toBeNull();
    expect(events[2].chosenBy).toBe('hiro');
    expect(toHubEvent(data('h', '2026-12-05T09:30:00.000Z', { chosen_by: 'house' })).chosenBy).toBe('house');
    expect(toHubEvent(data('s', '2026-12-05T09:30:00.000Z', { steps: [step('scheduler', '2026-12-05T09:30:00.000Z', null)] })).steps[0].took).toBeNull();
  });

  it('maps a held event, a wake-up and a look round', () => {
    const held = toHeldEvent({ ...data('h', '2026-12-05T23:20:00.000Z'), held_by: 'Quiet hours', held_words: 'quiet hours', review_at: '2026-12-06T07:00:00.000Z' });
    expect([held.heldBy, held.reviewAt]).toEqual(['Quiet hours', Date.parse('2026-12-06T07:00:00.000Z')]);
    const wake: WakeUpData = {
      id: 'ran-1', at: '2026-12-05T08:00:00.000Z', due_at: '2026-12-05T08:00:00.000Z', what: 'Due: "Take the pill"', part: 'reminders',
      set_by: 'Reminder keeper', repeats: 'Every day', state: 'ran', outcome: 'done', took_ms: 12, set_off: 'Due reminder: Sent', story_id: 's'
    };
    expect(toWakeup(wake)).toMatchObject({ what: 'Due: "Take the pill"', setBy: 'Reminder keeper', result: 'Due reminder: Sent', state: 'ran' });
    const round: LookRoundData = {
      id: 'look-1', at: '2026-12-05T10:00:00.000Z', person: 'Michel', took_ms: 2400, ai: null, outcome: '1 nothing yet', story_id: 'look',
      items: [{ reminder_id: 4, reminder: 'Passport', read: ['Its history'], outcome: 'nothing_yet', did: 'Next look Mon, Jan 4, 10:00 AM' }]
    };
    expect(toLookRound(round)).toMatchObject({ took: '2.4 s', ai: 'No AI call counted', items: [{ id: 4, result: 'Next look Mon, Jan 4, 10:00 AM' }] });
  });

  it('says durations, AI calls and story links in words', () => {
    expect([tookWords(4), tookWords(1400), tookWords(12_000)]).toEqual(['4 ms', '1.4 s', '12 s']);
    expect(aiWords(null)).toBeUndefined();
    expect(aiWords({ model: 'm', tokens_in: 1000, tokens_out: 840, cost: 0.0012, calls: 2 })).toBe('m · 1,840 tokens · $0.0012 · 2 calls');
    expect(storyLink('abc')).toBe('/logs?tab=stories&story=abc');
    expect(storyLink('')).toBe('/logs?tab=stories');
  });

  it('steps through the days', () => {
    expect(dayKey(new Date(2026, 11, 5, 23, 59))).toBe('2026-12-05');
    expect(shiftDay('2026-12-31', 1)).toBe('2027-01-01');
    expect(shiftDay('2026-03-01', -1)).toBe('2026-02-28');
  });
});

describe('filterEvents', () => {
  it('keeps every event, newest first, with no filter', () => {
    expect(ids({})).toEqual(['e4', 'e5', 'e3', 'e2', 'e1']);
  });

  it('keeps the picked kinds and verdicts', () => {
    expect(ids({ kinds: ['person_message'] })).toEqual(['e2']);
    expect(ids({ verdicts: ['held', 'dropped'] })).toEqual(['e4', 'e5']);
  });

  it('keeps the events a part worked on, and the words', () => {
    expect(ids({ part: 'turn' })).toEqual(['e2']);
    expect(ids({ query: 'quiet' })).toEqual(['e4']);
  });
});

describe('listRule', () => {
  it('names the rule that held or dropped an event, or held it before it passed; none for one that passed at once', () => {
    expect(events.map(listRule)).toEqual(['', '', 'Gap between messages Hiro starts', 'Quiet hours', 'Still worth sending']);
  });
});

describe('partCounts', () => {
  it('says what each part did that day', () => {
    const wakeups = [
      toWakeup({ id: 'a', at: '2026-12-05T08:00:00.000Z', due_at: '', what: '', part: 'reminders', set_by: '', repeats: '', state: 'ran', outcome: 'done', took_ms: 1, set_off: '', story_id: '' }),
      toWakeup({ id: 'b', at: '2026-12-06T08:00:00.000Z', due_at: '', what: '', part: 'reminders', set_by: '', repeats: '', state: 'waiting', outcome: '', took_ms: 0, set_off: '', story_id: '' })
    ];
    const counts = partCounts(events, wakeups, []);
    expect(counts.hub).toBe('5 events');
    expect(counts.gate).toBe('3 passed · 1 held · 1 dropped');
    expect(counts.turn).toBe('1 reply');
    expect(counts.reminders).toBe('3 events sent · 0 look rounds');
    expect(counts.scheduler).toBe('1 wake-up · 1 waiting');
  });

  it('counts a part only for the events it worked on', () => {
    expect(touches(events[4], 'gate')).toBe(true);
    expect(touches(events[4], 'delivery')).toBe(false);
  });
});
