// The initiation system on the Conversation journeys page (Hiro Row 1 - Mind B): the time trigger's wakes and memory
// extraction's runs as the page shows them, built from the core's answers (lib/api/mind-events.ts), and the three
// parts the system adds to the page's flow. Pure: no Svelte.
import { plural } from '$kit/format/number';
import type { ExtractionRunData, WakeData } from '$lib/api/mind-events';
import { aiWords, toJudgement, tookWords, type GateJudgement } from '../events-model';

/** How a wake ended. held: the gate refused the wake before any AI call. not_run: the turn couldn't run (no model
 * now, another character's conversation). message_held: Hiro wrote a message, and the gate holds it. held_sent: the
 * gate held the message, then let it go. dropped: the gate dropped it. not_sent: it couldn't be sent. */
export type WakeEnd = 'held' | 'not_run' | 'quiet' | 'failed' | 'sent' | 'message_held' | 'held_sent' | 'dropped' | 'not_sent';
export const WAKE_END_LABEL: Record<WakeEnd, string> = {
  held: 'Held by the gate',
  not_run: 'Not run',
  quiet: 'Stayed quiet',
  failed: 'Failed',
  sent: 'Sent',
  message_held: 'Message held',
  held_sent: 'Held, then sent',
  dropped: 'Message dropped',
  not_sent: 'Not sent'
};
export const WAKE_END_VARIANT = {
  held: 'warning',
  not_run: 'outline',
  quiet: 'outline',
  failed: 'destructive',
  sent: 'default',
  message_held: 'warning',
  held_sent: 'secondary',
  dropped: 'destructive',
  not_sent: 'destructive'
} as const satisfies Record<WakeEnd, string>;

/** The owner's note on a wake or a run: right or wrong, and a few words. */
export interface OwnerNote {
  verdict: 'right' | 'wrong' | null;
  words: string;
}

export interface Exchange {
  at: number;
  who: string;
  text: string;
}

/** What the initiation turn was shown. */
export interface Shown {
  /** The character's own text on how it reaches out; '' when it has none. */
  reachingOut: string;
  /** When the person and Hiro last talked; null when they never did. */
  lastTalked: number | null;
  about: { group: string; facts: string[] }[];
  mind: string[];
  /** The skills' lines, as the turn read them. */
  skills: string[];
  /** Hiro's last starts: `intent` is where it was going with one ('' for none). */
  starts: { at: number; text: string; intent: string; answered: boolean }[];
  /** The last messages of the conversation. */
  recent: Exchange[];
}

export interface Wake {
  id: string;
  recordId: number;
  at: number;
  person: string;
  character: string;
  frequency: string;
  ended: WakeEnd;
  /** How it ended, in the core's words. */
  words: string;
  /** The gate's answer to "may Hiro start anything now", before any AI call. */
  gate: GateJudgement | null;
  /** Not reached when the gate held the wake: no AI call was made. */
  shown: Shown | null;
  decision: { speak: boolean; skill: string; intent: string; whyNow: string; silenceReason: string } | null;
  ai?: string;
  took: string;
  /** at: when it was written. held: the gate's rule that held it at sending. sentAt: when it left, when it did. */
  message: { text: string; at: number; held: { rule: string; why: string; until: number | null } | null; sentAt: number | null; eventId: string } | null;
  /** null: no answer yet. */
  answer: { text: string; at: number } | null;
  storyId: string;
  note: OwnerNote;
}

export interface Edit {
  kind: string;
  where: string;
  what: string;
  before: string;
  /** Why it wasn't applied, when it wasn't. */
  why: string;
}

export interface ExtractionRun {
  id: string;
  recordId: number;
  at: number;
  person: string;
  outcome: string;
  exchanges: Exchange[];
  /** What the run was given beside the exchanges: memory as it stood, and the About you skill's questions that waited
   *  for an answer (none for a run kept before they were given). null for a run kept before this was. */
  given: { about: { group: string; facts: string[] }[]; items: string[]; asks?: string[] } | null;
  edits: Edit[];
  ai?: string;
  took: string;
  storyId: string;
  note: OwnerNote;
}

const ms = (iso: string) => new Date(iso).getTime();
const orNull = (iso: string) => (iso ? ms(iso) : null);
const toNote = (n: { verdict: string; words: string }): OwnerNote => ({
  verdict: n.verdict === 'right' || n.verdict === 'wrong' ? n.verdict : null,
  words: n.words
});

export function toWake(w: WakeData): Wake {
  return {
    id: w.id,
    recordId: w.record_id,
    at: ms(w.at),
    person: w.person,
    character: w.character,
    frequency: w.every,
    ended: (w.ended in WAKE_END_LABEL ? w.ended : 'not_run') as WakeEnd,
    words: w.words,
    gate: w.gate ? toJudgement(w.gate) : null,
    shown: w.shown && {
      reachingOut: w.shown.reaching_out ?? '',
      lastTalked: orNull(w.shown.last_talked),
      about: w.shown.about,
      mind: w.shown.mind,
      skills: w.shown.skills,
      starts: w.shown.starts.map((s) => ({ at: ms(s.at), text: s.words, intent: s.intent ?? '', answered: s.answered })),
      recent: w.shown.recent.map((r) => ({ at: ms(r.at), who: r.who, text: r.words }))
    },
    decision: w.decision && { speak: w.decision.speak, skill: w.decision.skill, intent: w.decision.intent, whyNow: w.decision.why_now, silenceReason: w.decision.silence_reason },
    ai: aiWords(w.ai),
    took: tookWords(w.took_ms),
    message: w.message && {
      text: w.message.text,
      at: ms(w.message.at),
      held: w.message.held && { rule: w.message.held.rule, why: w.message.held.words, until: orNull(w.message.held.until) },
      sentAt: orNull(w.message.sent_at),
      eventId: w.message.event_id
    },
    answer: w.answer && { text: w.answer.text, at: ms(w.answer.at) },
    storyId: w.story_id,
    note: toNote(w.note)
  };
}

export function toRun(r: ExtractionRunData): ExtractionRun {
  return {
    id: r.id,
    recordId: r.record_id,
    at: ms(r.at),
    person: r.person,
    outcome: r.outcome,
    exchanges: r.exchanges.map((x) => ({ at: ms(x.at), who: x.who, text: x.words })),
    given: r.given,
    edits: r.edits,
    ai: aiWords(r.ai),
    took: tookWords(r.took_ms),
    storyId: r.story_id,
    note: toNote(r.note)
  };
}

/** What a wake gave out, for its row: the message, why none was written, the gate's rule that held it, or how it
 * ended in the core's words. */
export const wakeOutcome = (w: Wake) =>
  w.message?.text ?? (w.decision?.silenceReason || (w.ended === 'held' && w.gate?.checks.find((c) => c.answer === 'wait')?.why) || w.words);

/** The kind of the event a wake's message becomes, as the core names it. */
export const START_KIND = 'hiro_wants_to_talk';

/** The flow's parts the initiation system adds, and the tab each opens. The first two are the names the core's
 * steps carry on an event's record. */
export type FlowPart = 'trigger' | 'initiation' | 'extraction';
export const FLOW_PART_NAME: Record<FlowPart, string> = {
  trigger: 'Time trigger',
  initiation: 'Initiation turn',
  extraction: 'Memory extraction'
};

/** The line under each of the three parts: what it did that day. */
export function flowCounts(wakes: Wake[], runs: ExtractionRun[]): Record<FlowPart, string> {
  const turns = wakes.filter((w) => w.decision);
  return {
    trigger: `${plural(wakes.length, 'wake')} · ${wakes.filter((w) => w.ended === 'held').length} held`,
    initiation: `${plural(turns.filter((w) => w.message).length, 'message')} · ${turns.filter((w) => !w.message).length} quiet`,
    extraction: `${plural(runs.length, 'run')} · ${plural(runs.reduce((n, r) => n + r.edits.length, 0), 'edit')}`
  };
}
