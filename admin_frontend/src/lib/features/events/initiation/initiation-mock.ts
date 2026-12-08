// mockup
// Mock data for the Events page's Initiation tab (Hiro Row 1 - Mind B, phase 1): the wakes of the time trigger, each
// with its blocks (the trigger, the gate's answer, what the turn was shown, Hiro's decision, the message, the
// answer), and memory extraction's runs with their edits. The real tab reads the core's wake and run records in
// phase 6. The people and what Hiro knows about them are the mock ones of the Memories page.
import { mockKnowledge, groupFacts, personName } from '$lib/features/hiro-knows/hiro-knows-mock';

const HOUR = 3_600_000;
const MIN = 60_000;

/** held: the gate refused the wake before any AI call. message_held: Hiro wrote a message, and the gate holds it.
 * held_sent: the gate held the message, then let it go. */
export type WakeEnd = 'held' | 'quiet' | 'sent' | 'message_held' | 'held_sent';
export const WAKE_END_LABEL: Record<WakeEnd, string> = {
  held: 'Held by the gate',
  quiet: 'Stayed quiet',
  sent: 'Sent',
  message_held: 'Message held',
  held_sent: 'Held, then sent'
};

/** The owner's note on a wake or a run: right or wrong, and a few words. */
export interface OwnerNote {
  verdict: 'right' | 'wrong' | null;
  words: string;
}

export interface GateCheck {
  rule: string;
  answer: 'pass' | 'wait';
  why: string;
}

/** What the initiation turn was shown. */
export interface Shown {
  when: string;
  silence: string;
  about: { group: string; facts: string[] }[];
  mind: string[];
  skills: { name: string; status: string }[];
  starts: { when: string; text: string; received: string }[];
  /** The last messages of the conversation. */
  recent: Exchange[];
  /** The character's text on how it reaches out. */
  way: string;
}

export interface Wake {
  id: string;
  at: number;
  person: string;
  ended: WakeEnd;
  frequency: string;
  gate: { may: boolean; until?: number; checks: GateCheck[] };
  /** Not reached when the gate held the wake: no AI call was made. */
  shown?: Shown;
  decision?: { speak: boolean; skill?: string | null; intent?: string; whyNow?: string; reason?: string; ai: string; took: string };
  /** at: when it was written. held: the gate's rule that held it at sending. sentAt: when it left, when it did. */
  message?: { text: string; at: number; held?: { rule: string; why: string; until: number }; sentAt?: number };
  /** null: no answer yet. */
  answer?: { text: string; at: number } | null;
  note: OwnerNote;
}

export interface Exchange {
  at: number;
  who: string;
  text: string;
}

export interface Edit {
  kind: 'Add a fact' | 'Change a fact' | 'Add an item' | 'Change an item' | 'Close an item' | 'Close an ask';
  where: string;
  what: string;
  before?: string;
}

export interface ExtractionRun {
  id: string;
  at: number;
  person: string;
  exchanges: Exchange[];
  /** What the run is given beside the exchanges: memory as it stands, the open asks, the date. */
  given: { about: { group: string; facts: string[] }[]; items: string[]; asks: string[] };
  edits: Edit[];
  ai: string;
  took: string;
  note: OwnerNote;
}

// The same text as the character's mock field (Characters > Hiro > prompts)
const WAY = [
  'Hiro writes first the way a close friend does: short, warm, never the same opener twice.',
  '',
  '- He backs off when a message gets no answer, and does not ask twice.',
  '- He never writes just to fill a silence at a busy hour.',
  '- A long silence is a reason to check in, lightly.'
].join(String.fromCharCode(10));

const AI = 'gpt-5-mini · 3,412 tokens in, 86 out · $0.0021';

const passes = (gap: string, today: string): GateCheck[] => [
  { rule: 'Hiro starts nothing', answer: 'pass', why: 'Switched off' },
  { rule: 'Quiet hours', answer: 'pass', why: 'Outside 11:00 PM to 7:00 AM' },
  { rule: 'Gap between starts', answer: 'pass', why: gap },
  { rule: 'Most starts in a day', answer: 'pass', why: today },
  { rule: 'Most unanswered', answer: 'pass', why: 'None waiting for an answer' },
  { rule: 'Most spent', answer: 'pass', why: 'Under the limit' }
];

export function mockWakes(now: number): Wake[] {
  const known = mockKnowledge(now);
  const start = new Date(now);
  start.setHours(0, 0, 0, 0);
  const today = start.getTime();
  const at = (hours: number) => today + hours * HOUR;

  const k = personName('karim');
  const n = personName('nadia');
  const beforeDinner: Exchange[] = [
    { at: at(-12) - 3 * MIN, who: k, text: 'Good. I gave up running by the way, the knee is done.' },
    { at: at(-12) - 3 * MIN, who: 'Hiro', text: 'Sorry to hear it. Swimming is easier on a knee, if you ever feel like it.' }
  ];
  const afterDinner: Exchange[] = [
    { at: at(-3) + 9 * MIN, who: k, text: 'End of January. Also the interview moved to Thursday, by the way.' },
    { at: at(-3) + 9 * MIN, who: 'Hiro', text: 'Thursday it is. Want to go over the questions before?' },
    { at: at(-3) + 14 * MIN, who: k, text: 'Maybe Wednesday night. The car is still at the garage, so I am stuck at home anyway.' }
  ];
  const nadiaLast: Exchange[] = [
    { at: at(-6), who: n, text: 'Exams all week, I will be marking papers until Thursday.' },
    { at: at(-6), who: 'Hiro', text: 'Good luck with the marking. I will keep it short this week.' }
  ];

  const shown = (person: string, when: string, silence: string, starts: Shown['starts'], recent: Exchange[]): Shown => ({
    when,
    silence,
    about: groupFacts(known[person].facts).map((g) => ({ group: g.group, facts: g.facts.map((f) => f.text) })),
    mind: known[person].items.map((i) => i.what),
    skills: known[person].skills.map((s) => ({ name: s.name, status: s.status })),
    starts,
    recent,
    way: WAY
  });
  const noNote: OwnerNote = { verdict: null, words: '' };
  const lastNight = { when: 'Yesterday, 9:00 PM', text: 'How did the dinner with the old gang go?', received: 'Answered warmly, 4 messages' };

  // The message Hiro wrote a second before quiet hours: the gate held it at sending, and let it go in the morning
  const heldText = 'Last day of marking tomorrow. Sleep well, you have earned it.';
  const released = now >= at(7);
  const goodNight = { when: 'Today, 7:00 AM', text: heldText, received: 'Answered, 1 message' };
  const nadiaMorning: Exchange[] = [
    { at: at(7), who: 'Hiro', text: heldText },
    { at: at(7) + 12 * MIN, who: n, text: 'Thank you! One more day.' }
  ];

  const wakes: Wake[] = [
    {
      id: 'w-n-22',
      at: at(-1) - 1000,
      person: 'nadia',
      ended: released ? 'held_sent' : 'message_held',
      frequency: 'Every hour',
      gate: { may: true, checks: passes('Last start 2 days ago', 'None today') },
      shown: shown('nadia', 'Late evening', 'Last talked 5 hours ago', [], nadiaLast),
      decision: {
        speak: true,
        skill: null,
        intent: 'Wish her a good night before the last day of exams',
        whyNow: 'Exams week ends tomorrow, and she said she marks papers until Thursday',
        ai: AI,
        took: '2.2 s'
      },
      message: {
        text: heldText,
        at: at(-1) + 1200,
        held: { rule: 'Quiet hours', why: 'Inside 11:00 PM to 7:00 AM', until: at(7) },
        sentAt: released ? at(7) : undefined
      },
      answer: now >= at(7) + 12 * MIN ? { text: 'Thank you! One more day.', at: at(7) + 12 * MIN } : null,
      note: noNote
    },
    {
      id: 'w-k-21',
      at: at(-3),
      person: 'karim',
      ended: 'sent',
      frequency: 'Every hour',
      gate: { may: true, checks: passes('Last start 26 hours ago', 'None today') },
      shown: shown('karim', 'Evening', 'Last talked 9 hours ago', [], beforeDinner),
      decision: { speak: true, skill: null, intent: 'Ask about the dinner with his university friends', whyNow: 'The dinner was last night and he sounded glad about it; the evening is when he writes long', ai: AI, took: '2.1 s' },
      message: { text: lastNight.text, at: at(-3) + 4000, sentAt: at(-3) + 4000 },
      answer: { text: 'Great, we laughed like we were 20 again. Hossam is moving back to Cairo!', at: at(-3) + 6 * MIN },
      note: { verdict: 'right', words: 'Good moment, natural opener.' }
    },
    {
      id: 'w-k-22',
      at: at(-2),
      person: 'karim',
      ended: 'quiet',
      frequency: 'Every hour',
      gate: { may: true, checks: passes('Last start 1 hour ago', '1 today') },
      shown: shown('karim', 'Late evening', 'Last talked 40 minutes ago', [lastNight], afterDinner),
      decision: { speak: false, reason: 'They talked 40 minutes ago and the conversation ended well. Nothing new since.', ai: AI, took: '1.6 s' },
      note: noNote
    },
    {
      id: 'w-k-23',
      at: at(-1),
      person: 'karim',
      ended: 'held',
      frequency: 'Every hour',
      gate: {
        may: false,
        until: at(7),
        checks: [
          { rule: 'Hiro starts nothing', answer: 'pass', why: 'Switched off' },
          { rule: 'Quiet hours', answer: 'wait', why: 'Inside 11:00 PM to 7:00 AM' }
        ]
      },
      note: noNote
    },
    {
      id: 'w-k-7',
      at: at(7),
      person: 'karim',
      ended: 'quiet',
      frequency: 'Every hour',
      gate: { may: true, checks: passes('Last start 10 hours ago', 'None today') },
      shown: shown('karim', 'Early morning', 'Last talked 9 hours ago', [lastNight], afterDinner),
      decision: { speak: false, reason: 'He slept badly this week and writes short in the morning. Later is kinder.', ai: AI, took: '1.8 s' },
      note: { verdict: 'wrong', words: 'A short good morning would have been fine.' }
    },
    {
      id: 'w-k-8',
      at: at(8),
      person: 'karim',
      ended: 'quiet',
      frequency: 'Every hour',
      gate: { may: true, checks: passes('Last start 11 hours ago', 'None today') },
      shown: shown('karim', 'Morning', 'Last talked 10 hours ago', [lastNight], afterDinner),
      decision: { speak: false, reason: 'A work morning, and nothing pressing. The results of the blood test are worth asking about, after the school run.', ai: AI, took: '1.7 s' },
      note: noNote
    },
    {
      id: 'w-k-9',
      at: at(9),
      person: 'karim',
      ended: 'sent',
      frequency: 'Every hour',
      gate: { may: true, checks: passes('Last start 12 hours ago', 'None today') },
      shown: shown('karim', 'Morning', 'Last talked 11 hours ago', [lastNight], afterDinner),
      decision: {
        speak: true,
        skill: null,
        intent: "Ask how Yara's blood test came out",
        whyNow: 'The results were due yesterday and he has not said how it went',
        ai: AI,
        took: '2.4 s'
      },
      message: { text: "Morning! Did Yara's results come in?", at: at(9) + 5000, sentAt: at(9) + 5000 },
      answer: null,
      note: noNote
    },
    {
      id: 'w-n-8',
      at: at(8),
      person: 'nadia',
      ended: 'quiet',
      frequency: 'Every hour',
      gate: { may: true, checks: passes('Last start 1 hour ago', '1 today') },
      shown: shown('nadia', 'Morning', 'Last talked 48 minutes ago', [goodNight], nadiaMorning),
      decision: { speak: false, reason: 'She is at school in exams week until the afternoon.', ai: AI, took: '1.5 s' },
      note: noNote
    },
    {
      id: 'w-n-9',
      at: at(9),
      person: 'nadia',
      ended: 'sent',
      frequency: 'Every hour',
      gate: { may: true, checks: passes('Last start 2 hours ago', '1 today') },
      shown: shown('nadia', 'Morning', 'Last talked 2 hours ago', [goodNight], nadiaMorning),
      decision: {
        speak: true,
        skill: 'About you',
        intent: 'Learn what she is reading',
        whyNow: 'Hiro knows little about her, and her break is about now',
        ai: AI,
        took: '2.9 s'
      },
      message: { text: 'A question for your break: which novel are you reading these days?', at: at(9) + 6000, sentAt: at(9) + 6000 },
      answer: { text: 'Ha, "The Yacoubian Building", again. Third time.', at: at(9) + 22 * MIN },
      note: noNote
    }
  ];
  return wakes.filter((w) => w.at <= now).sort((a, b) => b.at - a.at);
}

export function mockRuns(now: number): ExtractionRun[] {
  const start = new Date(now);
  start.setHours(0, 0, 0, 0);
  const today = start.getTime();
  const at = (hours: number, minutes = 0) => today + hours * HOUR + minutes * MIN;
  const noNote: OwnerNote = { verdict: null, words: '' };
  const hiro = 'Hiro';
  const known = mockKnowledge(now);
  const given = (person: string): ExtractionRun['given'] => ({
    about: groupFacts(known[person].facts).map((g) => ({ group: g.group, facts: g.facts.map((f) => f.text) })),
    items: known[person].items.map((i) => i.what),
    asks: known[person].skills[0].record.filter((e) => e.ended === 'open').map((e) => e.what)
  });
  const runs: ExtractionRun[] = [
    {
      id: 'r-n-1',
      at: at(9, 24),
      person: 'nadia',
      exchanges: [
        { at: at(9), who: hiro, text: 'A question for your break: which novel are you reading these days?' },
        { at: at(9, 22), who: personName('nadia'), text: 'Ha, "The Yacoubian Building", again. Third time.' },
        { at: at(9, 22), who: hiro, text: 'Third time! What keeps pulling you back to it?' }
      ],
      given: given('nadia'),
      edits: [
        { kind: 'Add a fact', where: 'About you › Likes', what: 'Rereads "The Yacoubian Building"; on her third read' },
        { kind: 'Close an ask', where: 'Skills › About you', what: 'Which novel are you reading now? Answered' }
      ],
      ai: 'gpt-5-mini · 1,904 tokens in, 112 out · $0.0013',
      took: '1.9 s',
      note: noNote
    },
    {
      id: 'r-k-2',
      at: at(-3, 20),
      person: 'karim',
      exchanges: [
        { at: at(-3), who: hiro, text: 'How did the dinner with the old gang go?' },
        { at: at(-3, 6), who: personName('karim'), text: 'Great, we laughed like we were 20 again. Hossam is moving back to Cairo!' },
        { at: at(-3, 6), who: hiro, text: 'That is big news. When does he land?' },
        { at: at(-3, 9), who: personName('karim'), text: 'End of January. Also the interview moved to Thursday, by the way.' },
        { at: at(-3, 9), who: hiro, text: 'Thursday it is. Want to go over the questions before?' },
        { at: at(-3, 14), who: personName('karim'), text: 'Maybe Wednesday night. The car is still at the garage, so I am stuck at home anyway.' }
      ],
      given: given('karim'),
      edits: [
        { kind: 'Change an item', where: 'Short-term', what: 'A job interview at a design office: its date is Thursday', before: 'Its date was Wednesday' },
        { kind: 'Add an item', where: 'Short-term', what: 'His friend Hossam moves back to Cairo at the end of January. Coming, normal' },
        { kind: 'Change an item', where: 'Short-term', what: 'The car is at the garage for its gearbox: last spoken of Yesterday' },
        { kind: 'Close an item', where: 'Short-term', what: 'Had dinner with old friends from university: he told how it went' }
      ],
      ai: 'gpt-5-mini · 2,655 tokens in, 201 out · $0.0019',
      took: '2.6 s',
      note: { verdict: 'right', words: '' }
    },
    {
      id: 'r-k-1',
      at: at(-12, 5),
      person: 'karim',
      exchanges: [
        { at: at(-12, -8), who: personName('karim'), text: 'Remind me, what time is the match tonight?' },
        { at: at(-12, -8), who: hiro, text: 'Al Ahly plays at 8:00 PM.' },
        { at: at(-12, -3), who: personName('karim'), text: 'Good. I gave up running by the way, the knee is done.' },
        { at: at(-12, -3), who: hiro, text: 'Sorry to hear it. Swimming is easier on a knee, if you ever feel like it.' }
      ],
      given: given('karim'),
      edits: [{ kind: 'Change a fact', where: 'About you › Health', what: 'Has a bad knee and stopped running', before: 'Runs three times a week' }],
      ai: 'gpt-5-mini · 1,720 tokens in, 64 out · $0.0011',
      took: '1.4 s',
      note: noNote
    }
  ];
  return runs.filter((r) => r.at <= now).sort((a, b) => b.at - a.at);
}
