// The screen for watching events go through Hiro's parts, for debugging (Hiro Row 1 - Mind - Design): every event
// reaches the event hub, passes the permission gate (pass, wait or drop), then a conversation turn or delivery. Beside
// them: the reminder agent's looks (the scheduler's jobs are on Background work). Here: the shape of what the screen shows (mapped from
// the core's answers, lib/api/mind-events.ts), the filters and the counts per part. Pure: no Svelte.
import { usd } from '$kit/format/money';
import { count, decimal, plural } from '$kit/format/number';
import { midnight, type DaySpan } from '$lib/format/day-span';
import type {
  AiCallData,
  EventStepData,
  GateJudgementData,
  HeldEventData,
  HubEventData,
  LookRoundData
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
/** The parts the initiation system adds to an event's steps (Hiro Row 1 - Mind B), as the core names them. */
const START_PART_NAME: Record<string, string> = { trigger: 'Time trigger', initiation: 'Initiation turn' };
/** A part's name; one the page doesn't know keeps the core's word. */
export const partName = (part: string) => PART_NAME[part as PartKey] ?? START_PART_NAME[part] ?? part;

/** The kinds of event the hub routes today, as the Kind filter offers them (the core's names). */
export type EventKind = 'person_message' | 'due_reminder' | 'reminder_check_in' | 'part_state' | 'hiro_wants_to_talk';
export const KIND_LABEL: Record<EventKind, string> = {
  person_message: 'Your message',
  due_reminder: 'Due reminder',
  reminder_check_in: 'Reminder check-in',
  part_state: "A part's state",
  hiro_wants_to_talk: 'Hiro wants to talk'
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
  const t = ai.tuning;
  const tuning = t
    ? ` · ${t.profile ? `${t.profile} profile, ` : ''}${t.max_tokens ? `${count(t.max_tokens)} tokens at most, ` : ''}thinking ${t.thinking}`
    : '';
  return `${ai.model} · ${count(ai.tokens_in + ai.tokens_out)} tokens · ${usd(ai.cost)}${calls}${tuning}`;
}

function toStep(s: EventStepData): Step {
  return { part: s.part, at: ms(s.at), took: s.ms === null ? null : tookWords(s.ms), ai: aiWords(s.ai), tookIn: s.took_in, gaveOut: s.gave_out };
}

export function toJudgement(j: GateJudgementData): GateJudgement {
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

// ---- the page's days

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

/** The days the page shows: a first and a last day, YYYY-MM-DD, the last included (the same day for one). */
export interface Days {
  first: string;
  last: string;
}

/** The most days the core reads at once (domain/mind_events.py, MAX_SPAN_DAYS). */
export const MAX_DAYS = 31;

export type Shortcut = 'today' | 'yesterday' | '7d' | '30d';
export const SHORTCUTS: { value: Shortcut; label: string }[] = [
  { value: 'today', label: 'Today' },
  { value: 'yesterday', label: 'Yesterday' },
  { value: '7d', label: '7 days' },
  { value: '30d', label: '30 days' }
];

/** A shortcut's days, up to today. */
export function shortcutDays(s: Shortcut, today: string): Days {
  if (s === 'yesterday') {
    const y = shiftDay(today, -1);
    return { first: y, last: y };
  }
  const back = { today: 0, '7d': 6, '30d': 29 }[s];
  return { first: shiftDay(today, -back), last: today };
}

/** The shortcut the days are, or null for days picked on the calendar. */
export const shortcutOf = (d: Days, today: string): Shortcut | null =>
  SHORTCUTS.find((x) => {
    const s = shortcutDays(x.value, today);
    return s.first === d.first && s.last === d.last;
  })?.value ?? null;

const keyTime = (key: string) => {
  const [y, m, d] = key.split('-').map(Number);
  return new Date(y, m - 1, d).getTime();
};

/** How many days: 1 for one day. */
export const dayCount = (d: Days) => Math.round((midnight(keyTime(d.last), 1) - keyTime(d.first)) / 86_400_000);

/** The days as the calendar picker holds them: the first day's midnight to the midnight after the last. */
export const toSpan = (d: Days): DaySpan => ({ from: keyTime(d.first), to: midnight(keyTime(d.last), 1) });

/** Days picked on the calendar, kept to what the core reads: never past today, and at most MAX_DAYS, ending on the
 * last day picked. */
export function fromSpan(s: DaySpan, today: string): Days {
  const picked = dayKey(new Date(midnight(s.to, -1)));
  const last = picked > today ? today : picked;
  const first = dayKey(new Date(s.from));
  const earliest = shiftDay(last, -(MAX_DAYS - 1));
  return { first: first < earliest ? earliest : first > last ? last : first, last };
}

/** The same number of days before (-1) or after (1); null after, when it would start after today. */
export function shiftDays(d: Days, dir: -1 | 1, today: string): Days | null {
  const n = dayCount(d) * dir;
  const out = { first: shiftDay(d.first, n), last: shiftDay(d.last, n) };
  return out.first > today ? null : out;
}

/** A list in groups of one day each, the newest day first; each group keeps the list's own order. */
export function byDay<T extends { at: number }>(items: T[]): { key: string; start: number; items: T[] }[] {
  const groups = new Map<string, { key: string; start: number; items: T[] }>();
  for (const x of items) {
    const key = dayKey(new Date(x.at));
    let g = groups.get(key);
    if (!g) {
      g = { key, start: keyTime(key), items: [] };
      groups.set(key, g);
    }
    g.items.push(x);
  }
  return [...groups.values()].sort((a, b) => b.start - a.start);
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
export function partCounts(events: HubEvent[], rounds: LookRound[]): Record<PartKey, string> {
  const by = (part: PartKey) => events.filter((e) => touches(e, part)).length;
  const verdict = (v: Verdict) => events.filter((e) => e.verdict === v).length;
  return {
    scheduler: 'Its jobs: Background work',
    reminders: `${plural(by('reminders'), 'event')} sent · ${plural(rounds.length, 'look round')}`,
    hub: plural(events.length, 'event'),
    gate: `${verdict('passed')} passed · ${verdict('held')} held · ${verdict('dropped')} dropped`,
    turn: plural(by('turn'), 'reply', 'replies'),
    delivery: `${plural(by('delivery'), 'message')} sent`
  };
}
