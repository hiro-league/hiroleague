// The screen for watching events go through Hiro's parts, for debugging (Hiro Row 1 - Mind - Design): every event
// reaches the event hub, passes the permission gate (pass, wait or drop), then a conversation turn or delivery. Beside
// them: the scheduler's wake-ups and the reminder agent's looks. Here: the shape of what the screen shows, the filters
// and the counts per part. Pure: no Svelte.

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

export type EventKind = 'message' | 'due' | 'checkin';
export const KIND_LABEL: Record<EventKind, string> = { message: 'Your message', due: 'Due reminder', checkin: 'Reminder check-in' };

/** What the gate did with it: passed, held and then passed or dropped, or still held now. */
export type Verdict = 'passed' | 'held' | 'dropped';
export const VERDICT_LABEL: Record<Verdict, string> = { passed: 'Passed', held: 'Held now', dropped: 'Dropped' };

export interface Fact {
  label: string;
  value: string;
}

/** One part's work on the event: what it took in and what it gave out. */
export interface Step {
  part: PartKey;
  at: number;
  took: string;
  /** The AI call it made, when it made one: the profile, the tokens and the cost. */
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
  kind: EventKind;
  /** What it carries, in a line. */
  about: string;
  forWhom: string;
  chosenBy: 'you' | 'hiro';
  pressing: 'normal' | 'very';
  wantsWording: boolean;
  verdict: Verdict;
  /** The rule that held or dropped it, for the list. */
  rule?: string;
  route: 'turn' | 'delivery' | null;
  /** How it ended, in a line. */
  outcome: string;
  /** Its story in the logs: core.reminder_due for a reminder's event, the conversation's story for a person's message. */
  story: { name: string; title: string };
  /** The story's id in the Logs page's Stories tab, when the mock has one. */
  storyId?: string;
  judgements: GateJudgement[];
  steps: Step[];
}

/** One wake-up in the scheduler's list. */
export interface Wakeup {
  id: string;
  at: number;
  /** How often it comes back; '' once. */
  repeats: string;
  setBy: 'Reminder keeper' | 'Permission gate';
  what: string;
  state: 'ran' | 'waiting';
  /** What it set off, when it ran. */
  result?: string;
}

export type LookOutcome = 'nothing' | 'checkin' | 'rewrote' | 'closed';
export const LOOK_OUTCOME_LABEL: Record<LookOutcome, string> = {
  nothing: 'Nothing to say yet',
  checkin: 'Something to say',
  rewrote: 'Words rewritten',
  closed: 'Closed'
};

/** One round of next looks: the reminder agent reads the reminders whose next look has come, in one AI call. */
export interface LookRound {
  id: string;
  at: number;
  /** Its story in the logs: the name and the title. */
  story: string;
  took: string;
  ai: string;
  items: { reminder: string; read: string[]; outcome: LookOutcome; result: string }[];
}

export interface EventFilters {
  kinds: EventKind[];
  verdicts: Verdict[];
  /** Only the events a part worked on; null for all. */
  part: PartKey | null;
  query: string;
}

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
        (!q || `${e.about} ${e.outcome} ${e.rule ?? ''}`.toLowerCase().includes(q))
    )
    .sort((a, b) => b.at - a.at);
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** The line under each part in the flow: what it did today. */
export function partCounts(events: HubEvent[], wakeups: Wakeup[], rounds: LookRound[]): Record<PartKey, string> {
  const by = (part: PartKey) => events.filter((e) => touches(e, part)).length;
  const verdict = (v: Verdict) => events.filter((e) => e.verdict === v).length;
  const sent = events.filter((e) => e.kind !== 'message').length;
  return {
    scheduler: `${plural(wakeups.filter((w) => w.state === 'ran').length, 'wake-up')} · ${wakeups.filter((w) => w.state === 'waiting').length} waiting`,
    reminders: `${plural(sent, 'event')} sent · ${plural(rounds.length, 'look round')}`,
    hub: plural(events.length, 'event'),
    gate: `${verdict('passed')} passed · ${verdict('held')} held · ${verdict('dropped')} dropped`,
    turn: plural(by('turn'), 'reply', 'replies'),
    delivery: `${plural(by('delivery'), 'message')} sent`
  };
}
