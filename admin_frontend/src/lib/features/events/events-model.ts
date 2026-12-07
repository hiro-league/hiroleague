// The screen for watching events go through Hiro's parts, for debugging (Hiro Row 1 - Mind - Design): every event
// reaches the event hub, passes the permission gate (pass, wait or drop), then a conversation turn or delivery. Beside
// them: the scheduler's wake-ups and the reminder agent's looks. Here: the shape of what the screen shows (mapped from
// the core's answers, lib/api/mind-events.ts), the filters and the counts per part. Pure: no Svelte.
import { usd } from '$kit/format/money';
import { count, decimal, plural } from '$kit/format/number';
import type {
  AiCallData,
  EventStepData,
  GateJudgementData,
  HeldEventData,
  HubEventData,
  LookRoundData,
  WakeUpData
} from '$lib/api/mind-events';

export type PartKey = 'scheduler' | 'reminders' | 'hub' | 'gate' | 'turn' | 'delivery';

export const PARTS: { key: PartKey; name: string }[] = [
  { key: 'scheduler', name: 'Scheduler' },
  { key: 'reminders', name: 'Reminder system' },
  { key: 'hub', name: 'Event hub' },
  { key: 'gate', name: 'Permission gate' },
  { key: 'turn', name: 'Conversation turn' },
  { key: 'delivery', name: 'Delivery' }
];
export const PART_NAME = Object.fromEntries(PARTS.map((p) => [p.key, p.name])) as Record<PartKey, string>;
/** A part's name; one the page doesn't know keeps the core's word. */
export const partName = (part: string) => PART_NAME[part as PartKey] ?? part;

/** The kinds of event the hub routes today, as the Kind filter offers them (the core's names). */
export type EventKind = 'person_message' | 'due_reminder' | 'reminder_check_in' | 'part_state';
export const KIND_LABEL: Record<EventKind, string> = {
  person_message: 'Your message',
  due_reminder: 'Due reminder',
  reminder_check_in: 'Reminder check-in',
  part_state: "A part's state"
};

/** Who chose an event's moment, as the page says it: you, Hiro, or the house (a notice about the core itself). */
export const CHOSEN_LABEL: Record<HubEvent['chosenBy'], string> = { you: 'You', hiro: 'Hiro', house: 'The house' };

/** What the gate did with it: passed, held and then passed or dropped, or still held now. */
export type Verdict = 'passed' | 'held' | 'dropped';
export const VERDICT_LABEL: Record<Verdict, string> = { passed: 'Passed', held: 'Held now', dropped: 'Dropped' };

export interface Fact {
  label: string;
  value: string;
}

/** One part's work on the event: what it took in and what it gave out. */
export interface Step {
  part: string;
  at: number;
  /** How long it took, in words; null for a part with no time of its own (the scheduler). */
  took: string | null;
  /** The AI call it made, when it made one: the model, the tokens and the cost. */
  ai?: string;
  tookIn: Fact[];
  gaveOut: Fact[];
}

/** One rule of the gate, in the design's order, and its answer; "next" is "nothing to say": the rules after it decide. */
export interface RuleCheck {
  rule: string;
  answer: 'pass' | 'next' | 'wait' | 'drop';
  why: string;
}

/** One time the gate judged the event: when it arrived, and at each review while it held it. */
export interface GateJudgement {
  at: number;
  checks: RuleCheck[];
  verdict: 'pass' | 'wait' | 'drop';
  /** Until when it waits, for a wait. */
  until?: number;
}

export interface HubEvent {
  id: string;
  at: number;
  kind: string;
  kindLabel: string;
  /** What it carries, in a line. */
  about: string;
  forWhom: string;
  chosenBy: 'you' | 'hiro' | 'house';
  pressing: string;
  explicit: boolean;
  wantsWording: boolean;
  verdict: Verdict;
  /** The rule that held or dropped it, for the list (and the one that let it pass, in its journey). */
  rule: string;
  route: 'turn' | 'delivery' | null;
  /** How it ended, in a line. */
  outcome: string;
  /** Its story in the Logs page's Stories tab ('' when it has none). */
  storyId: string;
  judgements: GateJudgement[];
  steps: Step[];
}

/** An event the gate holds now: the rule that holds it and when it is judged again. */
export interface HeldEvent extends HubEvent {
  heldBy: string;
  reviewAt: number | null;
}

/** One wake-up in the scheduler's list. */
export interface Wakeup {
  id: string;
  at: number;
  /** How often it comes back: "Once", "Every day". */
  repeats: string;
  setBy: string;
  what: string;
  state: 'ran' | 'waiting';
  /** What it set off, when it ran. */
  result: string;
  storyId: string;
}

export type LookOutcome = 'nothing_yet' | 'check_in' | 'changed' | 'over' | 'skipped' | 'left_out' | 'not_read';
export const LOOK_OUTCOME_LABEL: Record<LookOutcome, string> = {
  nothing_yet: 'Nothing to say yet',
  check_in: 'Something to say',
  changed: 'Words rewritten',
  over: 'Closed',
  skipped: 'Not kept',
  left_out: 'Left out',
  not_read: 'Not read'
};
export const lookOutcomeLabel = (o: string) => LOOK_OUTCOME_LABEL[o as LookOutcome] ?? o;

/** One round of next looks: the reminder agent reads the reminders whose next look has come, in one AI call. */
export interface LookRound {
  id: string;
  at: number;
  person: string;
  /** What came of it, in a line ("1 nothing yet, 2 check-in planned"). */
  outcome: string;
  storyId: string;
  took: string;
  ai: string;
  items: { id: number; reminder: string; read: string[]; outcome: string; result: string }[];
}

// ---- from the core's answers

const ms = (iso: string) => new Date(iso).getTime();

/** How long a part took: "4 ms", "1.4 s". */
export const tookWords = (n: number) => (n < 1000 ? `${count(n)} ms` : `${decimal(n / 1000)} s`);

/** A part's AI calls in a line: "openai:gpt-5 · 520 tokens · $0.0005" (with how many calls when more than one). */
export function aiWords(ai: AiCallData | null): string | undefined {
  if (!ai) return undefined;
  const calls = ai.calls > 1 ? ` · ${plural(ai.calls, 'call')}` : '';
  return `${ai.model} · ${count(ai.tokens_in + ai.tokens_out)} tokens · ${usd(ai.cost)}${calls}`;
}

function toStep(s: EventStepData): Step {
  return { part: s.part, at: ms(s.at), took: s.ms === null ? null : tookWords(s.ms), ai: aiWords(s.ai), tookIn: s.took_in, gaveOut: s.gave_out };
}

function toJudgement(j: GateJudgementData): GateJudgement {
  return {
    at: ms(j.at),
    verdict: j.verdict,
    until: j.until ? ms(j.until) : undefined,
    checks: j.checks.map((c) => ({ rule: c.label, answer: c.answer, why: c.words }))
  };
}

export function toHubEvent(e: HubEventData): HubEvent {
  return {
    id: e.id,
    at: ms(e.at),
    kind: e.kind,
    kindLabel: e.kind_label || KIND_LABEL[e.kind as EventKind] || e.kind,
    about: e.about,
    forWhom: e.for_whom,
    chosenBy: e.chosen_by === 'hiro' || e.chosen_by === 'house' ? e.chosen_by : 'you',
    pressing: e.pressing,
    explicit: e.explicit,
    wantsWording: e.wants_wording,
    verdict: e.verdict,
    rule: e.rule,
    route: e.route === 'turn' || e.route === 'delivery' ? e.route : null,
    outcome: e.outcome,
    storyId: e.story_id,
    judgements: e.judgements.map(toJudgement),
    steps: e.steps.map(toStep)
  };
}

export function toHeldEvent(e: HeldEventData): HeldEvent {
  return { ...toHubEvent(e), heldBy: e.held_by, reviewAt: e.review_at ? ms(e.review_at) : null };
}

export function toWakeup(w: WakeUpData): Wakeup {
  return { id: w.id, at: ms(w.at), repeats: w.repeats, setBy: w.set_by, what: w.what, state: w.state, result: w.set_off, storyId: w.story_id };
}

export function toLookRound(r: LookRoundData): LookRound {
  return {
    id: r.id,
    at: ms(r.at),
    person: r.person,
    outcome: r.outcome,
    storyId: r.story_id,
    took: tookWords(r.took_ms),
    ai: aiWords(r.ai) ?? 'No AI call counted',
    items: r.items.map((i) => ({ id: i.reminder_id, reminder: i.reminder, read: i.read, outcome: i.outcome, result: i.did }))
  };
}

/** The link to a story in the Logs page's Stories tab; the tab itself when there is none. */
export const storyLink = (storyId: string) => (storyId ? `/logs?tab=stories&story=${encodeURIComponent(storyId)}` : '/logs?tab=stories');

// ---- the page's day

/** A day as the core asks for it: "2026-12-05" (the browser's, the home's, day). */
export function dayKey(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** The day ``by`` days from ``key``. */
export function shiftDay(key: string, by: number): string {
  const [y, m, d] = key.split('-').map(Number);
  return dayKey(new Date(y, m - 1, d + by));
}

// ---- filters and counts

export interface EventFilters {
  kinds: string[];
  verdicts: Verdict[];
  /** Only the events a part worked on; null for all. */
  part: PartKey | null;
  query: string;
}

/** The rule the list names beside the gate's verdict: the one that held or dropped it, or held it before it passed;
 * none for an event that passed at once. */
export const listRule = (e: HubEvent) => (e.verdict !== 'passed' || e.judgements.length > 1 ? e.rule : '');

/** Whether a part worked on the event. */
export const touches = (e: HubEvent, part: PartKey) => e.steps.some((s) => s.part === part);

/** The events the filters keep: any picked kind, any picked verdict, the part, and the words. Newest first. */
export function filterEvents(events: HubEvent[], f: EventFilters): HubEvent[] {
  const q = f.query.trim().toLowerCase();
  return events
    .filter(
      (e) =>
        (f.kinds.length === 0 || f.kinds.includes(e.kind)) &&
        (f.verdicts.length === 0 || f.verdicts.includes(e.verdict)) &&
        (f.part === null || touches(e, f.part)) &&
        (!q || `${e.about} ${e.outcome} ${e.rule}`.toLowerCase().includes(q))
    )
    .sort((a, b) => b.at - a.at);
}

/** The line under each part in the flow: what it did that day. */
export function partCounts(events: HubEvent[], wakeups: Wakeup[], rounds: LookRound[]): Record<PartKey, string> {
  const by = (part: PartKey) => events.filter((e) => touches(e, part)).length;
  const verdict = (v: Verdict) => events.filter((e) => e.verdict === v).length;
  return {
    scheduler: `${plural(wakeups.filter((w) => w.state === 'ran').length, 'wake-up')} · ${wakeups.filter((w) => w.state === 'waiting').length} waiting`,
    reminders: `${plural(by('reminders'), 'event')} sent · ${plural(rounds.length, 'look round')}`,
    hub: plural(events.length, 'event'),
    gate: `${verdict('passed')} passed · ${verdict('held')} held · ${verdict('dropped')} dropped`,
    turn: plural(by('turn'), 'reply', 'replies'),
    delivery: `${plural(by('delivery'), 'message')} sent`
  };
}
