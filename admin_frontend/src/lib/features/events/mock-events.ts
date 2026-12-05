// mockup: one day of events, wake-ups and look rounds, as the parts of plan A would record them. The day is the
// latest whole day: today once it is late in the evening, otherwise yesterday. The parts' own records replace it.
import type { Fact, GateJudgement, HubEvent, LookRound, RuleCheck, Step, Wakeup } from './events-model';

export interface MockDay {
  day: number;
  events: HubEvent[];
  wakeups: Wakeup[];
  rounds: LookRound[];
}

const facts = (pairs: [string, string][]): Fact[] => pairs.map(([label, value]) => ({ label, value }));

/** The gate's rules in the design's order; the first answer decides. A moment the person chose passes at once. */
const always = (why: string): RuleCheck[] => [{ rule: 'A moment you chose', answer: 'pass', why }];

/** A moment Hiro chose: the first two rules have nothing to say, then each limit, then, at a review, its value. */
function limits(over: Partial<Record<string, [RuleCheck['answer'], string]>> = {}): RuleCheck[] {
  const all: [string, string][] = [
    ['Hiro starts nothing', 'Off'],
    ['Gap between messages Hiro starts', 'More than 4 hours since the last'],
    ['Quiet hours', 'Outside 11 PM to 7 AM'],
    ['Most messages Hiro starts in a day', 'Under 8 today'],
    ['Most left unanswered in a day', 'Under 3 today'],
    ['Most spent on them in a day', 'Under $0.20 today']
  ];
  const checks: RuleCheck[] = [
    { rule: 'A moment you chose', answer: 'next', why: 'Hiro chose this moment' },
    { rule: 'Strong importance', answer: 'next', why: 'The reminder is of medium importance' }
  ];
  for (const [rule, why] of all) {
    const o = over[rule];
    checks.push({ rule, answer: o?.[0] ?? 'pass', why: o?.[1] ?? why });
    if (o && o[0] !== 'pass') return checks; // the first rule that answers wait or drop decides
  }
  const lost = over['Lost its value'];
  if (lost) checks.push({ rule: 'Lost its value', answer: lost[0], why: lost[1] });
  return checks;
}

export function mockEvents(now: number = Date.now()): MockDay {
  const d = new Date(now);
  const late = d.getHours() >= 23;
  const day = new Date(d.getFullYear(), d.getMonth(), d.getDate() - (late ? 0 : 1), 12).getTime();
  const t = (h: number, m = 0, days = 0) => {
    const x = new Date(day);
    x.setDate(x.getDate() + days);
    x.setHours(h, m, 0, 0);
    return x.getTime();
  };
  const step = (part: Step['part'], at: number, took: string, tookIn: [string, string][], gaveOut: [string, string][], ai?: string): Step => ({
    part,
    at,
    took,
    ai,
    tookIn: facts(tookIn),
    gaveOut: facts(gaveOut)
  });
  const hub = (at: number, kind: string, chosen: string, pressing = 'Normal'): Step =>
    step('hub', at, '2 ms', [['Kind', kind], ['For', 'Michel'], ['Who chose the moment', chosen], ['How pressing', pressing]], [['Handed to', 'The permission gate']]);
  const pass = (at: number, checks = limits()): GateJudgement => ({ at, checks, verdict: 'pass' });
  const gate = (at: number, verdict: string, why: string): Step => step('gate', at, '3 ms', [['Your limits', 'Quiet 11 PM to 7 AM · gap 4 hours · 8 a day, 3 unanswered · $0.20 a day']], [['Answer', verdict], ['Why', why]]);
  const message = (at: number, words: string): Step =>
    step('hub', at, '2 ms', [['Kind', 'Your message'], ['From', 'Michel, on WhatsApp'], ['Words', words]], [['Handed to', 'The permission gate']]);

  const events: HubEvent[] = [
    {
      id: 'e1',
      at: t(8),
      kind: 'due',
      about: 'Take the pill',
      forWhom: 'Michel',
      chosenBy: 'you',
      pressing: 'normal',
      wantsWording: false,
      verdict: 'passed',
      route: 'delivery',
      outcome: 'Sent in plain words: Hiro does not follow up on it',
      story: { name: 'core.reminder_due', title: 'Take the pill, Michel' },
      judgements: [pass(t(8), always('A due reminder always passes'))],
      steps: [
        step('scheduler', t(8), '1 ms', [['Wake-up', '8:00 AM, every day'], ['Set by', 'Reminder keeper']], [['Woke', 'Reminder keeper']]),
        step('reminders', t(8), '4 ms', [['Reminder', 'Take the pill'], ['Hiro follows up', 'Off']], [['Event', 'Due reminder, plain words']]),
        hub(t(8), 'Due reminder', 'You'),
        gate(t(8), 'Pass', 'A due reminder always passes'),
        step('delivery', t(8), '0.6 s', [['Wording', 'None: plain words'], ['Text', 'Reminder: take the pill.']], [['Sent', 'WhatsApp, delivered'], ['Saved', "In Michel's conversation, marked as started by Hiro"]])
      ]
    },
    {
      id: 'e2',
      at: t(8, 12),
      kind: 'message',
      about: '"Remind me to renew my passport before the June trip"',
      forWhom: 'Hiro',
      chosenBy: 'you',
      pressing: 'normal',
      wantsWording: false,
      verdict: 'passed',
      route: 'turn',
      outcome: 'Hiro kept a new reminder and said so',
      story: { name: 'core.chat_turn', title: 'Chat turn (the hub and the gate are steps of it)' },
      judgements: [pass(t(8, 12), always("A person's message always passes"))],
      steps: [
        message(t(8, 12), 'Remind me to renew my passport before the June trip'),
        gate(t(8, 12), 'Pass', "A person's message always passes"),
        step(
          'turn',
          t(8, 12),
          '3.1 s',
          [['Message', 'Remind me to renew my passport before the June trip']],
          [['Reminders tool', 'Add: "Renew the passport before the Lisbon trip in June. He asked for it."'], ['Reminder agent', 'New reminder, next look Mon, Jan 4'], ['Reply', '"I\'ll remind you in January, with time to spare."']],
          'Chat · 2,140 tokens · $0.0021, and the reminder agent · 610 tokens · $0.0004'
        )
      ]
    },
    {
      id: 'e3',
      storyId: 'mock-mind-due-bank',
      at: t(9, 30),
      kind: 'due',
      about: 'Call the bank when they open',
      forWhom: 'Michel',
      chosenBy: 'you',
      pressing: 'normal',
      wantsWording: true,
      verdict: 'passed',
      route: 'delivery',
      outcome: 'Sent in the character\'s words',
      story: { name: 'core.reminder_due', title: 'Call the bank when they open, Michel' },
      judgements: [pass(t(9, 30), always('A due reminder always passes'))],
      steps: [
        step('scheduler', t(9, 30), '1 ms', [['Wake-up', '9:30 AM, once'], ['Set by', 'Reminder keeper']], [['Woke', 'Reminder keeper']]),
        step('reminders', t(9, 30), '5 ms', [['Reminder', 'Call the bank when they open'], ['Hiro follows up', 'On']], [['Event', 'Due reminder, to be worded']]),
        hub(t(9, 30), 'Due reminder', 'You'),
        gate(t(9, 30), 'Pass', 'A due reminder always passes'),
        step(
          'delivery',
          t(9, 30),
          '1.4 s',
          [['About', 'Call the bank about the blocked card; they open at 9:30']],
          [['Text', '"The bank is open now. Want to call about the card before the morning fills up?"'], ['Sent', 'WhatsApp, delivered'], ['Saved', "In Michel's conversation, marked as started by Hiro"]],
          'Wording · 480 tokens · $0.0004'
        )
      ]
    },
    {
      id: 'e4',
      at: t(11, 5),
      kind: 'message',
      about: '"Paid the electricity bill, and the card is sorted"',
      forWhom: 'Hiro',
      chosenBy: 'you',
      pressing: 'normal',
      wantsWording: false,
      verdict: 'passed',
      route: 'turn',
      outcome: 'Hiro closed two reminders: "Good job"',
      story: { name: 'core.chat_turn', title: 'Chat turn (the hub and the gate are steps of it)' },
      judgements: [pass(t(11, 5), always("A person's message always passes"))],
      steps: [
        message(t(11, 5), 'Paid the electricity bill, and the card is sorted'),
        gate(t(11, 5), 'Pass', "A person's message always passes"),
        step(
          'turn',
          t(11, 5),
          '2.6 s',
          [['Message', 'Paid the electricity bill, and the card is sorted']],
          [['Reminders tool', 'Find: open, "bill", "bank" → 2 found; Done × 2'], ['Reply', '"Good job, both off your list."']],
          'Chat · 1,980 tokens · $0.0019'
        )
      ]
    },
    {
      id: 'e5',
      at: t(13, 10),
      kind: 'checkin',
      about: 'Did the test results come?',
      forWhom: 'Michel',
      chosenBy: 'hiro',
      pressing: 'normal',
      wantsWording: true,
      verdict: 'passed',
      rule: 'Gap between messages Hiro starts',
      route: 'delivery',
      outcome: 'Held 20 minutes by the gap, then sent',
      story: { name: 'core.reminder_due', title: 'The test results (check-in), Michel' },
      judgements: [
        {
          at: t(13, 10),
          checks: limits({ 'Gap between messages Hiro starts': ['wait', 'The last was at 9:30 AM; 4 hours ends at 1:30 PM'] }),
          verdict: 'wait',
          until: t(13, 30)
        },
        pass(t(13, 30))
      ],
      steps: [
        step('reminders', t(13, 10), '6 ms', [['Look round', '10:00 AM'], ['Reminder', 'The test results']], [['Event', 'Reminder check-in, to be worded']]),
        hub(t(13, 10), 'Reminder check-in', 'Hiro'),
        gate(t(13, 10), 'Wait until 1:30 PM', 'Gap between messages Hiro starts'),
        step('scheduler', t(13, 30), '1 ms', [['Wake-up', '1:30 PM, set by the gate']], [['Woke', 'The permission gate, to review']]),
        gate(t(13, 30), 'Pass', 'Every rule passes'),
        step(
          'delivery',
          t(13, 30),
          '1.2 s',
          [['About', 'The test results were due this morning; he has not mentioned them']],
          [['Text', '"Any news from the lab? Hoping it\'s all good."'], ['Sent', 'WhatsApp, delivered'], ['Saved', "In Michel's conversation, marked as started by Hiro"]],
          'Wording · 450 tokens · $0.0004'
        )
      ]
    },
    {
      id: 'e6',
      storyId: 'mock-mind-due-water',
      at: t(16),
      kind: 'checkin',
      about: 'Drink water',
      forWhom: 'Michel',
      chosenBy: 'hiro',
      pressing: 'normal',
      wantsWording: true,
      verdict: 'dropped',
      rule: 'Lost its value',
      route: null,
      outcome: 'Held by the gap, then dropped at 5:30 PM: worth sending only until 5 PM',
      story: { name: 'core.reminder_due', title: 'Drink water (check-in), Michel' },
      judgements: [
        {
          at: t(16),
          checks: limits({ 'Gap between messages Hiro starts': ['wait', 'The last was at 1:30 PM; 4 hours ends at 5:30 PM'] }),
          verdict: 'wait',
          until: t(17, 30)
        },
        { at: t(17, 30), checks: limits({ 'Lost its value': ['drop', 'Worth sending until 5:00 PM'] }), verdict: 'drop' }
      ],
      steps: [
        step('reminders', t(16), '5 ms', [['Look round', '10:00 AM'], ['Reminder', 'Drink water']], [['Event', 'Reminder check-in, worth sending until 5:00 PM']]),
        hub(t(16), 'Reminder check-in', 'Hiro'),
        gate(t(16), 'Wait until 5:30 PM', 'Gap between messages Hiro starts'),
        step('scheduler', t(17, 30), '1 ms', [['Wake-up', '5:30 PM, set by the gate']], [['Woke', 'The permission gate, to review']]),
        gate(t(17, 30), 'Drop', 'No longer worth sending')
      ]
    },
    {
      id: 'e7',
      at: t(18, 30),
      kind: 'due',
      about: 'Take out the trash, and answer Sam\'s invitation',
      forWhom: 'Michel',
      chosenBy: 'you',
      pressing: 'normal',
      wantsWording: true,
      verdict: 'passed',
      route: 'delivery',
      outcome: 'Two reminders due together, sent as one message',
      story: { name: 'core.reminder_due', title: "Take out the trash; Answer Sam's invitation, Michel" },
      judgements: [pass(t(18, 30), always('A due reminder always passes'))],
      steps: [
        step('scheduler', t(18, 30), '1 ms', [['Wake-up', '6:30 PM, two reminders']], [['Woke', 'Reminder keeper']]),
        step('reminders', t(18, 30), '7 ms', [['Reminders', 'Take out the trash; Answer Sam\'s invitation']], [['Events', 'Two due reminders, together']]),
        hub(t(18, 30), 'Due reminder × 2', 'You'),
        gate(t(18, 30), 'Pass', 'A due reminder always passes'),
        step(
          'delivery',
          t(18, 30),
          '1.6 s',
          [['About', 'The trash before the morning pickup; Sam\'s invitation, due Monday']],
          [['Text', '"Two things for this evening: the trash goes out, and Sam is waiting for your answer."'], ['Sent', 'WhatsApp, delivered'], ['Saved', "In Michel's conversation, marked as started by Hiro"]],
          'Wording · 520 tokens · $0.0005'
        )
      ]
    },
    {
      id: 'e8',
      storyId: 'mock-mind-turn-karim',
      at: t(21, 10),
      kind: 'message',
      about: '"Karim is coming over tomorrow evening"',
      forWhom: 'Hiro',
      chosenBy: 'you',
      pressing: 'normal',
      wantsWording: false,
      verdict: 'passed',
      route: 'turn',
      outcome: 'Hiro brought back the book reminder',
      story: { name: 'core.chat_turn', title: 'Chat turn (the hub and the gate are steps of it)' },
      judgements: [pass(t(21, 10), always("A person's message always passes"))],
      steps: [
        message(t(21, 10), 'Karim is coming over tomorrow evening'),
        gate(t(21, 10), 'Pass', "A person's message always passes"),
        step(
          'turn',
          t(21, 10),
          '2.9 s',
          [['Message', 'Karim is coming over tomorrow evening']],
          [['Reminders tool', 'Find: person "Karim" → Ask Karim for the book back'], ['Reminder agent', 'Change: next look tomorrow, 6:00 PM'], ['Reply', '"Nice! I\'ll remind you to ask him for Dune before he arrives."']],
          'Chat · 2,060 tokens · $0.0020, and the reminder agent · 580 tokens · $0.0004'
        )
      ]
    },
    {
      id: 'e9',
      at: t(23, 20),
      kind: 'checkin',
      about: "Did you answer Sam's invitation?",
      forWhom: 'Michel',
      chosenBy: 'hiro',
      pressing: 'normal',
      wantsWording: true,
      verdict: 'held',
      rule: 'Quiet hours',
      route: null,
      outcome: 'Held by quiet hours until 7:00 AM',
      story: { name: 'core.reminder_due', title: "Answer Sam's invitation (check-in), Michel" },
      judgements: [{ at: t(23, 20), checks: limits({ 'Quiet hours': ['wait', 'Quiet from 11 PM to 7 AM'] }), verdict: 'wait', until: t(7, 0, 1) }],
      steps: [
        step('reminders', t(23, 20), '5 ms', [['Look round', '6:00 PM'], ['Reminder', "Answer Sam's wedding invitation"]], [['Event', 'Reminder check-in, to be worded']]),
        hub(t(23, 20), 'Reminder check-in', 'Hiro'),
        gate(t(23, 20), 'Wait until 7:00 AM', 'Quiet hours')
      ]
    }
  ];

  const wakeups: Wakeup[] = [
    { id: 'w1', at: t(8), repeats: 'Every day', setBy: 'Reminder keeper', what: 'Due: Take the pill', state: 'ran', result: 'A due reminder' },
    { id: 'w2', at: t(9, 30), repeats: '', setBy: 'Reminder keeper', what: 'Due: Call the bank when they open', state: 'ran', result: 'A due reminder' },
    { id: 'w3', at: t(10), repeats: '', setBy: 'Reminder keeper', what: 'Next looks: 3 reminders', state: 'ran', result: 'A look round (core.reminder_look)' },
    { id: 'w4', at: t(13, 30), repeats: '', setBy: 'Permission gate', what: 'Review: the gap ends', state: 'ran', result: 'A gate review (core.gate_review): 1 passed' },
    { id: 'w5', at: t(17, 30), repeats: '', setBy: 'Permission gate', what: 'Review: the gap ends', state: 'ran', result: 'A gate review (core.gate_review): 1 dropped' },
    { id: 'w6', at: t(18), repeats: '', setBy: 'Reminder keeper', what: 'Next looks: 3 reminders', state: 'ran', result: 'A look round (core.reminder_look)' },
    { id: 'w7', at: t(18, 30), repeats: 'Every week', setBy: 'Reminder keeper', what: "Due: Take out the trash; Answer Sam's invitation", state: 'ran', result: 'Two due reminders' },
    { id: 'w8', at: t(7, 0, 1), repeats: '', setBy: 'Permission gate', what: 'Review: quiet hours end', state: 'waiting' },
    { id: 'w9', at: t(8, 0, 1), repeats: 'Every day', setBy: 'Reminder keeper', what: 'Due: Take the pill', state: 'waiting' },
    { id: 'w10', at: t(18, 0, 1), repeats: '', setBy: 'Reminder keeper', what: 'Next look: Ask Karim for the book back', state: 'waiting' }
  ];

  const read = ['Its words and settings', 'Its history', 'The date and time now'];
  const rounds: LookRound[] = [
    {
      id: 'r1',
      at: t(10),
      story: 'core.reminder_look · Read 3 reminders, set 2 check-ins',
      took: '2.4 s',
      ai: 'Reminder agent · 1,840 tokens · $0.0012',
      items: [
        { reminder: 'Renew the passport before the June trip', read, outcome: 'nothing', result: 'Next look Mon, Jan 4, 10:00 AM' },
        { reminder: 'The test results', read, outcome: 'checkin', result: 'A check-in at 1:10 PM: "Did the results come?"' },
        { reminder: 'Drink water', read, outcome: 'checkin', result: 'A check-in at 4:00 PM, worth sending until 5:00 PM' }
      ]
    },
    {
      id: 'r2',
      at: t(18),
      story: 'core.reminder_look · Read 3 reminders, set 1 check-in, rewrote 1, closed 1',
      took: '2.1 s',
      ai: 'Reminder agent · 1,720 tokens · $0.0011',
      items: [
        { reminder: "Answer Sam's wedding invitation", read, outcome: 'checkin', result: 'A check-in at 11:20 PM: "Did you answer Sam?"' },
        { reminder: "Lina's exam", read, outcome: 'rewrote', result: 'The exam is over: now "Ask Lina how her exam went"' },
        { reminder: 'The winter sale at the bookshop', read, outcome: 'closed', result: 'Dropped: the sale ended' }
      ]
    }
  ];

  return { day, events, wakeups, rounds };
}
