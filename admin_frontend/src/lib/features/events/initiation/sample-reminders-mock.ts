// mockup
// Sample rows for the Events page's reminder side (Hiro Row 1 - Mind B, phase 1), so the mockup shows the reminders
// and the initiation system in the one flow together: the people's messages, due reminders and reminder check-ins as
// events, the scheduler's wake-ups and the reminder agent's look rounds. In the page's own shapes (events-model.ts);
// the people are the mock ones. They show beside what the core really recorded, while the mockup is on.
import type { GateJudgement, HeldEvent, HubEvent, LookRound, RuleCheck, Step, Verdict, Wakeup } from '../events-model';

const HOUR = 3_600_000;
const MIN = 60_000;
const AI = 'openai:gpt-5-mini · 1,240 tokens · $0.0009';

const LIMITS = (gap: RuleCheck, day = 'None today'): RuleCheck[] => [
  { rule: 'Hiro starts nothing', answer: 'next', why: 'Switched off' },
  { rule: 'Quiet hours', answer: 'next', why: 'Outside 11:00 PM to 7:00 AM' },
  gap,
  { rule: 'Most starts in a day', answer: 'next', why: day },
  { rule: 'Most unanswered', answer: 'next', why: 'None waiting for an answer' },
  { rule: 'Most spent', answer: 'pass', why: 'Under the limit' }
];
const ALWAYS = (rule: string, why: string): RuleCheck[] => [{ rule, answer: 'pass', why }];

const hubAndGate = (at: number, kind: string, verdict: string): Step[] => [
  { part: 'hub', at, took: '2 ms', tookIn: [{ label: 'Event', value: kind }], gaveOut: [{ label: 'Sent to', value: 'Permission gate' }] },
  { part: 'gate', at, took: '3 ms', tookIn: [{ label: 'Event', value: kind }], gaveOut: [{ label: 'Verdict', value: verdict }] }
];

interface Sample {
  events: HubEvent[];
  held: HeldEvent[];
  wakeups: Wakeup[];
  rounds: LookRound[];
}

/** The sample rows of the day shown: what had happened by now, and (today) the wake-ups still waiting. */
export function sampleReminders(now: number, day: string, dayOf: (at: number) => string): Sample {
  const start = new Date(now);
  start.setHours(0, 0, 0, 0);
  const at = (hours: number, minutes = 0) => start.getTime() + hours * HOUR + minutes * MIN;

  const message = (id: string, when: number, who: string, text: string, outcome: string): HubEvent => ({
    id,
    at: when,
    kind: 'person_message',
    kindLabel: 'Your message',
    about: text,
    forWhom: who,
    chosenBy: 'you',
    pressing: '',
    explicit: true,
    wantsWording: false,
    verdict: 'passed',
    rule: 'A person’s message',
    route: 'turn',
    outcome,
    storyId: '',
    judgements: [{ at: when, verdict: 'pass', checks: ALWAYS('A person’s message', 'Always passes') }],
    steps: [
      ...hubAndGate(when, 'Your message', 'Passed'),
      { part: 'turn', at: when, took: '3.1 s', ai: AI, tookIn: [{ label: 'Message', value: text }], gaveOut: [{ label: 'Reply', value: outcome }] }
    ]
  });

  const due = (id: string, when: number, who: string, text: string): HubEvent => ({
    id,
    at: when,
    kind: 'due_reminder',
    kindLabel: 'Due reminder',
    about: text,
    forWhom: who,
    chosenBy: 'you',
    pressing: 'strong',
    explicit: true,
    wantsWording: true,
    verdict: 'passed',
    rule: 'Due reminder',
    route: 'delivery',
    outcome: 'Sent',
    storyId: '',
    judgements: [{ at: when, verdict: 'pass', checks: ALWAYS('Due reminder', 'The time the person set always passes') }],
    steps: [
      { part: 'scheduler', at: when, took: null, tookIn: [{ label: 'Wake-up', value: text }], gaveOut: [{ label: 'Woke', value: 'Reminder system' }] },
      { part: 'reminders', at: when, took: '1.2 s', ai: AI, tookIn: [{ label: 'Reminder', value: text }], gaveOut: [{ label: 'Event', value: 'Due reminder, worded' }] },
      ...hubAndGate(when, 'Due reminder', 'Passed'),
      { part: 'delivery', at: when + 1500, took: '290 ms', tookIn: [{ label: 'Message', value: text }], gaveOut: [{ label: 'Sent to', value: `${who}, in the conversation` }] }
    ]
  });

  const checkIn = (id: string, when: number, who: string, text: string, verdict: Verdict, judgements: GateJudgement[], rule: string, outcome: string): HubEvent => ({
    id,
    at: when,
    kind: 'reminder_check_in',
    kindLabel: 'Reminder check-in',
    about: text,
    forWhom: who,
    chosenBy: 'hiro',
    pressing: 'medium',
    explicit: false,
    wantsWording: true,
    verdict,
    rule,
    route: verdict === 'passed' ? 'delivery' : null,
    outcome,
    storyId: '',
    judgements,
    steps: [
      { part: 'reminders', at: when, took: '2.4 s', ai: AI, tookIn: [{ label: 'Look round', value: 'The reminders whose next look had come' }], gaveOut: [{ label: 'Event', value: 'Reminder check-in' }] },
      ...hubAndGate(when, 'Reminder check-in', verdict === 'passed' ? 'Passed' : verdict === 'held' ? `Waits: ${rule}` : `Dropped: ${rule}`),
      ...(verdict === 'passed'
        ? [{ part: 'delivery', at: (judgements.at(-1)?.at ?? when) + 1800, took: '310 ms', tookIn: [{ label: 'Message', value: text }], gaveOut: [{ label: 'Sent to', value: `${who}, in the conversation` }] }]
        : [])
    ]
  });

  const gapHeld = now < at(17);
  const insurance = 'The car insurance renews in 8 days. Want me to list what to compare?';
  const events: HubEvent[] = [
    due('s-due-match', at(-4), 'Karim', 'Al Ahly plays at 8:00 PM'),
    message('s-msg-garage', at(8, 5), 'Karim', 'Remind me to call the garage at 4', 'Replied, and made 1 reminder'),
    message('s-msg-novel', at(9, 22), 'Nadia', 'Ha, "The Yacoubian Building", again. Third time.', 'Replied'),
    checkIn(
      's-check-insurance',
      at(13),
      'Karim',
      insurance,
      gapHeld ? 'held' : 'passed',
      [
        {
          at: at(13),
          verdict: 'wait',
          until: at(17),
          checks: LIMITS({ rule: 'Gap between starts', answer: 'wait', why: 'Last start 4 hours ago; the gap is 8 hours' }, '1 today')
        },
        ...(gapHeld ? [] : [{ at: at(17), verdict: 'pass' as const, checks: LIMITS({ rule: 'Gap between starts', answer: 'next', why: 'Last start 8 hours ago' }, '1 today') }])
      ],
      'Gap between starts',
      gapHeld ? 'Waits at the gate' : 'Sent'
    ),
    checkIn(
      's-check-dentist',
      at(13),
      'Nadia',
      "Yara's dentist still has no date. Shall I look for one this week?",
      'dropped',
      [{ at: at(13), verdict: 'drop', checks: [{ rule: 'Still worth saying', answer: 'drop', why: 'Nadia booked it herself this morning' }] }],
      'Still worth saying',
      'Dropped'
    ),
    due('s-due-garage', at(16), 'Karim', 'Call the garage about the gearbox')
  ];

  const wakeups: Wakeup[] = [
    { id: 's-w-match', at: at(-4), repeats: 'Once', setBy: 'Reminder system', what: 'Al Ahly plays at 8:00 PM', state: 'ran', result: 'A due reminder', storyId: '' },
    { id: 's-w-look', at: at(13), repeats: 'Once', setBy: 'Reminder system', what: 'Next look: 2 reminders of Karim and Nadia', state: 'ran', result: 'A look round', storyId: '' },
    { id: 's-w-garage', at: at(16), repeats: 'Once', setBy: 'Reminder system', what: 'Call the garage about the gearbox', state: now >= at(16) ? 'ran' : 'waiting', result: now >= at(16) ? 'A due reminder' : '', storyId: '' },
    { id: 's-w-gate', at: at(17), repeats: 'Once', setBy: 'Permission gate', what: 'Judge again: the car insurance check-in', state: now >= at(17) ? 'ran' : 'waiting', result: now >= at(17) ? 'Passed' : '', storyId: '' },
    { id: 's-w-wake', at: at(new Date(now).getHours() + 1), repeats: 'Every hour', setBy: 'Time trigger', what: 'Wake for Karim and Nadia', state: 'waiting', result: '', storyId: '' }
  ];

  const rounds: LookRound[] = [
    {
      id: 's-round-1',
      at: at(13),
      person: 'Karim, Nadia',
      outcome: '1 check-in, 1 nothing yet',
      storyId: '',
      took: '2.4 s',
      ai: AI,
      items: [
        { id: 1, reminder: 'Renew the car insurance', read: ['The reminder', 'The last messages'], outcome: 'check_in', result: `Check-in: "${insurance}"` },
        { id: 2, reminder: 'The holidays: his mother visits', read: ['The reminder'], outcome: 'nothing_yet', result: 'Next look in 6 days' }
      ]
    }
  ];

  const past = <T extends { at: number }>(list: T[]) => list.filter((x) => dayOf(x.at) === day && x.at <= now);
  const heldNow = events.filter((e) => e.verdict === 'held' && e.at <= now);
  return {
    events: past(events),
    held: heldNow.map((e) => ({ ...e, heldBy: e.rule, reviewAt: e.judgements[0]?.until ?? null })),
    wakeups: wakeups.filter((w) => dayOf(w.at) === day && (w.at <= now || w.state === 'waiting')),
    rounds: past(rounds)
  };
}
