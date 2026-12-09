// The Events page (Hiro Row 1 - Mind A): what Hiro's parts did on one of the house's days, for debugging them.
// Answered by the core (admin_svelte/routes/mind_events.py); the shapes follow its *Out models.
import { api } from '$kit/api/client';

export type FactData = { label: string; value: string };

/** A part's AI calls, added up: the model, the tokens and the cost. */
export type AiCallData = { model: string; tokens_in: number; tokens_out: number; cost: number; calls: number };

/** One part's work on an event; `ms` null when the part takes no time of its own (the scheduler). */
export type EventStepData = {
  part: string;
  at: string;
  ms: number | null;
  took_in: FactData[];
  gave_out: FactData[];
  ai: AiCallData | null;
};

/** One rule the gate read and its answer: "next" is nothing to say, the rules after it decide. */
export type RuleCheckData = { rule: string; label: string; answer: 'pass' | 'next' | 'wait' | 'drop'; words: string };

/** One time the gate judged an event; `until` ('' for none) when a wait ends. */
export type GateJudgementData = {
  at: string;
  verdict: 'pass' | 'wait' | 'drop';
  until: string;
  story_id: string;
  checks: RuleCheckData[];
};

export type HubEventData = {
  /** Its sending id. */
  id: string;
  at: string;
  /** person_message, due_reminder, reminder_check_in, or another kind the hub routes. */
  kind: string;
  kind_label: string;
  about: string;
  for_whom: string;
  chosen_by: 'person' | 'hiro' | 'house' | string;
  pressing: string;
  explicit: boolean;
  wants_wording: boolean;
  verdict: 'passed' | 'held' | 'dropped';
  /** The rule that held or dropped it (or let it pass), as a person names it. */
  rule: string;
  words: string;
  /** turn, delivery, or '' when it went nowhere. */
  route: string;
  outcome: string;
  story_id: string;
  judgements: GateJudgementData[];
  steps: EventStepData[];
};

export type MindEventsData = { day: string; events: HubEventData[] };

export type HeldEventData = HubEventData & { held_by: string; held_words: string; review_at: string };
export type MindHeldData = { held: HeldEventData[] };

export type LookItemData = {
  reminder_id: number;
  reminder: string;
  read: string[];
  /** nothing_yet, check_in, changed, over, skipped, left_out or not_read. */
  outcome: string;
  did: string;
};
export type LookRoundData = {
  id: string;
  at: string;
  person: string;
  took_ms: number;
  ai: AiCallData | null;
  outcome: string;
  story_id: string;
  items: LookItemData[];
};
export type MindLooksData = { day: string; rounds: LookRoundData[] };

const onDay = (path: string, day: string) => `${path}?${new URLSearchParams({ day })}`;

export const getMindEvents = (day: string, signal?: AbortSignal) => api<MindEventsData>(onDay('mind/events', day), { signal });
export const getMindHeld = (signal?: AbortSignal) => api<MindHeldData>('mind/held', { signal });
export const getMindLooks = (day: string, signal?: AbortSignal) => api<MindLooksData>(onDay('mind/looks', day), { signal });

// ---- the Initiation view (Hiro Row 1 - Mind B): the time trigger's wakes and memory extraction's runs

/** The owner's note on a wake or a run; verdict '' for none yet. */
export type OwnerNoteData = { verdict: 'right' | 'wrong' | ''; words: string };
export type GroupFactsData = { group: string; facts: string[] };
export type SaidData = { who: string; at: string; words: string };

/** What the initiation turn was shown. */
export type WakeShownData = {
  /** The character's own text on how it reaches out (absent on a wake kept before it was given). */
  reaching_out?: string;
  last_talked: string;
  about: GroupFactsData[];
  mind: string[];
  skills: string[];
  starts: { at: string; words: string; intent?: string; answered: boolean }[];
  recent: SaidData[];
};

export type WakeData = {
  id: string;
  /** The record's number: what a note is left on. */
  record_id: number;
  at: string;
  person: string;
  character: string;
  every: string;
  /** held, not_run, quiet, failed, or for a wake that wrote a message: sent, message_held, held_sent, dropped, not_sent. */
  ended: string;
  words: string;
  gate: GateJudgementData | null;
  shown: WakeShownData | null;
  decision: { speak: boolean; skill: string; intent: string; why_now: string; reason: string } | null;
  ai: AiCallData | null;
  took_ms: number;
  message: { text: string; at: string; held: { rule: string; words: string; until: string } | null; sent_at: string; event_id: string } | null;
  answer: { text: string; at: string } | null;
  story_id: string;
  note: OwnerNoteData;
};
export type MindWakesData = { day: string; wakes: WakeData[] };

export type ExtractionRunData = {
  id: string;
  record_id: number;
  at: string;
  person: string;
  took_ms: number;
  ai: AiCallData | null;
  outcome: string;
  story_id: string;
  exchanges: SaidData[];
  edits: { kind: string; where: string; what: string; before: string; why: string }[];
  given: { about: GroupFactsData[]; items: string[]; asks?: string[] } | null;
  note: OwnerNoteData;
};
export type MindExtractionRunsData = { day: string; runs: ExtractionRunData[] };

export const getMindWakes = (day: string, signal?: AbortSignal) => api<MindWakesData>(onDay('mind/wakes', day), { signal });
export const getMindExtractionRuns = (day: string, signal?: AbortSignal) =>
  api<MindExtractionRunsData>(onDay('mind/extraction-runs', day), { signal });

/** Leave the owner's note on a wake or a run. */
export const putMindNote = (kind: 'wake' | 'run', recordId: number, verdict: 'right' | 'wrong', words: string) =>
  api<{ kind: string; record_id: number; verdict: string; words: string }>('mind/note', {
    method: 'PUT',
    body: { kind, record_id: recordId, verdict, words }
  });
