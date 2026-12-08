// mockup
// The Events page's one flow, for a message Hiro starts (Hiro Row 1 - Mind B, phase 1): a wake whose turn wrote a
// message becomes the event "Hiro wants to talk", which reaches the event hub, the permission gate and delivery as a
// reminder's event does. Here: that event built from a mock wake, in the page's own shape (events-model.ts), and the
// lines under the flow's three new parts. The real events come from the core in phase 6.
import { plural } from '$kit/format/number';
import { personName } from '$lib/features/hiro-knows/hiro-knows-mock';
import type { GateJudgement, HeldEvent, HubEvent, RuleCheck, Step } from '../events-model';
import type { ExtractionRun, Wake } from './initiation-mock';

export const START_KIND = 'hiro_wants_to_talk';
export const START_KIND_LABEL = 'Hiro wants to talk';

/** The flow's parts the initiation system adds, and the tab each opens. */
export type FlowPart = 'trigger' | 'initiation' | 'extraction';
export const FLOW_PART_NAME: Record<FlowPart, string> = {
  trigger: 'Time trigger',
  initiation: 'Initiation turn',
  extraction: 'Memory extraction'
};

const checks = (w: Wake): RuleCheck[] => w.gate.checks.map((c) => ({ rule: c.rule, answer: c.answer, why: c.why }));

/** The event a wake's message is: null for a wake that wrote none. */
export function wakeEvent(w: Wake): HubEvent | null {
  const m = w.message;
  if (!m || !w.decision) return null;
  const who = personName(w.person);
  const held = m.held;
  const arrival: GateJudgement = held
    ? {
        at: m.at,
        verdict: 'wait',
        until: held.until,
        checks: checks(w).map((c) => (c.rule === held.rule ? { ...c, answer: 'wait', why: held.why } : c))
      }
    : { at: m.at, verdict: 'pass', checks: checks(w) };
  const review: GateJudgement[] = held && m.sentAt ? [{ at: m.sentAt, verdict: 'pass', checks: checks(w) }] : [];
  const steps: Step[] = [
    {
      part: FLOW_PART_NAME.trigger,
      at: w.at,
      took: null,
      tookIn: [
        { label: 'Wake', value: w.frequency },
        { label: 'Person', value: who }
      ],
      gaveOut: [{ label: 'Gate', value: 'Hiro may start a conversation now' }]
    },
    {
      part: FLOW_PART_NAME.initiation,
      at: w.at,
      took: w.decision.took,
      ai: w.decision.ai,
      tookIn: [
        { label: 'Shown', value: `About you, short-term memory, ${plural(w.shown?.skills.length ?? 0, 'skill')}, the last starts and messages` },
        { label: 'Skill read', value: w.decision.skill ?? 'None' }
      ],
      gaveOut: [
        { label: 'Intent', value: w.decision.intent ?? '' },
        { label: 'Message', value: m.text }
      ]
    },
    { part: 'hub', at: m.at, took: '2 ms', tookIn: [{ label: 'Event', value: START_KIND_LABEL }], gaveOut: [{ label: 'Sent to', value: 'Permission gate' }] },
    {
      part: 'gate',
      at: m.at,
      took: '3 ms',
      tookIn: [{ label: 'Event', value: START_KIND_LABEL }],
      gaveOut: [{ label: 'Verdict', value: held ? `Waits: ${held.rule}` : 'Passed' }]
    }
  ];
  if (m.sentAt) {
    steps.push({
      part: 'delivery',
      at: m.sentAt,
      took: '310 ms',
      tookIn: [{ label: 'Message', value: m.text }],
      gaveOut: [{ label: 'Sent to', value: `${who}, in the conversation` }]
    });
  }
  return {
    id: `start-${w.id}`,
    at: m.at,
    kind: START_KIND,
    kindLabel: START_KIND_LABEL,
    about: m.text,
    forWhom: who,
    chosenBy: 'hiro',
    pressing: 'weak',
    explicit: false,
    wantsWording: false,
    verdict: m.sentAt ? 'passed' : 'held',
    rule: held?.rule ?? '',
    route: 'delivery',
    outcome: !m.sentAt ? 'Waits at the gate' : w.answer ? 'Sent · answered' : 'Sent · no answer yet',
    storyId: '',
    judgements: [arrival, ...review],
    steps
  };
}

/** The same event as the gate's waiting list shows it, while the gate holds it. */
export function heldEvent(w: Wake): HeldEvent | null {
  const e = wakeEvent(w);
  const held = w.message?.held;
  return e && held && !w.message?.sentAt ? { ...e, heldBy: held.rule, reviewAt: held.until } : null;
}

/** The line under each of the three parts: what it did that day. */
export function flowCounts(wakes: Wake[], runs: ExtractionRun[]): Record<FlowPart, string> {
  const turns = wakes.filter((w) => w.decision);
  return {
    trigger: `${plural(wakes.length, 'wake')} · ${wakes.length - turns.length} held`,
    initiation: `${plural(turns.filter((w) => w.message).length, 'message')} · ${turns.filter((w) => !w.message).length} quiet`,
    extraction: `${plural(runs.length, 'run')} · ${plural(runs.reduce((n, r) => n + r.edits.length, 0), 'edit')}`
  };
}
