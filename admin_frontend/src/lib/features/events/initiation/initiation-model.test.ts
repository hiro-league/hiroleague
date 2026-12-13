import { describe, expect, it } from 'vitest';
import type { ExtractionRunData, WakeData } from '$lib/api/mind-events';
import { flowCounts, toRun, toWake, wakeOutcome } from './initiation-model';

const AT = '2026-12-09T08:00:00.000Z';
const wake = (over: Partial<WakeData> = {}): WakeData => ({
  id: 'wake-1',
  record_id: 1,
  at: AT,
  person: 'Misho',
  character: 'Hiro',
  every: 'Every hour',
  ended: 'quiet',
  words: 'stayed quiet',
  gate: { at: AT, verdict: 'pass', until: '', story_id: '', checks: [{ rule: 'quiet_hours', label: 'Quiet hours', answer: 'next', words: 'Outside' }] },
  shown: { reaching_out: 'Never ask twice.', last_talked: '', about: [], mind: [], skills: ['- About you: 2 asked'], starts: [{ at: AT, words: 'How was dinner?', intent: 'Ask about the dinner', answered: true }], recent: [] },
  decision: { speak: false, skill: '', intent: '', why_now: '', silence_reason: 'We talked an hour ago' },
  ai: null,
  took_ms: 800,
  message: null,
  answer: null,
  story_id: '',
  note: { verdict: '', words: '' },
  ...over
});
const run = (edits: number): ExtractionRunData => ({
  id: 'run-1',
  record_id: 1,
  at: AT,
  person: 'Misho',
  took_ms: 1400,
  ai: null,
  outcome: '',
  story_id: '',
  exchanges: [{ who: 'Misho', at: AT, words: 'I gave up running' }],
  edits: Array.from({ length: edits }, () => ({ kind: 'Add a fact', where: 'Health', what: 'gave up running', before: '', why: '' })),
  given: null,
  note: { verdict: 'wrong', words: 'No' }
});

describe('the initiation view model', () => {
  it('reads a quiet wake: its gate, what it was shown, its reason and no note', () => {
    const w = toWake(wake());
    expect(w.gate?.checks[0]).toEqual({ rule: 'Quiet hours', answer: 'next', why: 'Outside' });
    expect(w.shown?.lastTalked).toBeNull();
    expect(w.shown?.starts[0]).toMatchObject({ text: 'How was dinner?', intent: 'Ask about the dinner', answered: true });
    expect(w.shown?.reachingOut).toBe('Never ask twice.');
    expect(w.note.verdict).toBeNull();
    expect(w.took).toBe('800 ms');
    expect(wakeOutcome(w)).toBe('We talked an hour ago');
  });

  it("a wake's row shows its message, else the gate's words", () => {
    const sent = toWake(wake({ ended: 'held_sent', message: { text: 'Hi', at: AT, held: { rule: 'Quiet hours', words: 'In quiet hours', until: '' }, sent_at: AT, event_id: 'start:1:x' } }));
    expect(wakeOutcome(sent)).toBe('Hi');
    expect(sent.message?.held).toEqual({ rule: 'Quiet hours', why: 'In quiet hours', until: null });
    const refused = { at: AT, verdict: 'wait' as const, until: AT, story_id: '', checks: [{ rule: 'quiet_hours', label: 'Quiet hours', answer: 'wait' as const, words: 'Quiet hours, until 7:00 AM' }] };
    const held = toWake(wake({ ended: 'held', words: 'held by the gate, quiet hours', gate: refused, shown: null, decision: null }));
    expect(wakeOutcome(held)).toBe('Quiet hours, until 7:00 AM');
    expect(wakeOutcome(toWake(wake({ ended: 'not_run', words: 'not run: no AI profile', shown: null, decision: null })))).toBe('not run: no AI profile');
    expect(toWake(wake({ ended: 'something new' })).ended).toBe('not_run');
  });

  it('counts what each part did that day', () => {
    const wakes = [toWake(wake()), toWake(wake({ ended: 'held', shown: null, decision: null })), toWake(wake({ ended: 'sent', message: { text: 'Hi', at: AT, held: null, sent_at: AT, event_id: '' } }))];
    expect(flowCounts(wakes, [toRun(run(2)), toRun(run(0))])).toEqual({
      trigger: '3 wakes · 1 held',
      initiation: '1 message · 1 quiet',
      extraction: '2 runs · 2 edits'
    });
    expect(toRun(run(1)).note).toEqual({ verdict: 'wrong', words: 'No' });
  });
});
