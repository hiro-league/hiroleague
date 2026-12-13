// mockup
// Mock data for the Mind B mockups (Hiro Row 1 - Mind B, phase 1): what Hiro knows about a person (About you, in
// groups), what is on their mind (short-term memory) and the skills with their record. The people are made up.
// Nothing here is read from the core; the real page reads it in phase 4.

const HOUR = 3_600_000;
const DAY = 24 * HOUR;

export interface MockPerson {
  id: string;
  name: string;
}

export const MOCK_PEOPLE: MockPerson[] = [
  { id: 'karim', name: 'Karim' },
  { id: 'nadia', name: 'Nadia' },
  { id: 'yara', name: 'Yara' }
];

export const personName = (id: string) => MOCK_PEOPLE.find((p) => p.id === id)?.name ?? id;

/** One lasting fact Hiro knows about a person; it belongs to one group. */
export interface AboutFact {
  id: string;
  group: string;
  text: string;
}

export type ItemKind = 'happened' | 'coming' | 'going_on';
export type ItemWeight = 'minor' | 'normal' | 'major';

export const KIND_LABEL: Record<ItemKind, string> = { happened: 'Happened', coming: 'Coming', going_on: 'Going on' };
export const WEIGHT_LABEL: Record<ItemWeight, string> = { minor: 'Minor', normal: 'Normal', major: 'Major' };

/** One thing on a person's mind. */
export interface ShortItem {
  id: string;
  what: string;
  kind: ItemKind;
  weight: ItemWeight;
  /** Its own date, when it has one (test results on a day). */
  date: number | null;
  /** The day the person last spoke of it. */
  lastSpoken: number;
  /** The day it stops mattering. */
  until: number;
  /** Its date passed and the person has not said how it went. */
  outcomeUnknown?: boolean;
  /** The reminder system tells its time. */
  hasReminder?: boolean;
}

export type AskEnd = 'open' | 'answered' | 'refused';
export const ASK_END_LABEL: Record<AskEnd, string> = { open: 'Open', answered: 'Answered', refused: 'Refused' };

/** One thing a skill did with a person: for About you, one question asked. */
export interface SkillEntry {
  id: string;
  what: string;
  at: number;
  ended: AskEnd;
}

export interface Skill {
  id: string;
  name: string;
  /** The index line: when the skill applies. */
  applies: string;
  /** One line built from the skill's record for this person. */
  status: string;
  text: string;
  record: SkillEntry[];
}

export interface Knowledge {
  facts: AboutFact[];
  items: ShortItem[];
  skills: Skill[];
}

const ABOUT_YOU_TEXT = `A friend gets to know someone over months, a little at a time. What you know about the person is under "About" them. Anything that isn't there, you don't know yet.

To start:
- Ask the one thing a friend would be curious about next. One question, in your own voice, never a list.
- Tie it to what is on their mind, or to what they just said, when you can.
- Light things first: their days, their work, what they like. What weighs more comes later, when they open the door themselves.
- When you start a conversation with this skill, your intent names the one thing you are asking, in a few words ("his age", "what she does on weekends").

As the conversation goes on:
- When they answer, react to what they said first, the way a person would. A friend is interested; a friend is not filling a form.
- Then carry on in the same line: a follow-up on what they just told you, or the next thing you are curious about. One question at a time, and not in every message.
- When they tell you about themselves unasked, listen and follow. Ask only what helps them go on.

When to leave it:
- They resist: a short answer, a change of subject, a joke to get out of it, "why do you ask?". Drop that question for good and follow them.
- You have enough for now: they told you a few things, or the talk is going somewhere else. Follow them. There is always another day.
- Never overdo it. A few questions in one conversation is already a lot.

Never:
- A question your status lists as asked. One with no answer yet is theirs to answer when they want; one they refused stays closed.
- Something "About" them already answers.
- Saying that you are learning, collecting or remembering anything about them.

You save nothing yourself. What they tell you is remembered by itself.`;

// A made-up second skill, to show the tab with more than one
const WIND_DOWN_TEXT = `Help the person put a heavy day down before they sleep.

- Only in the evening, and only when their day sounded heavy.
- Ask one light question about the day, never about what went wrong.
- When they answer short, wish them a good night and stop.
- Not two evenings in a row.`;

const windDown = (status: string, record: SkillEntry[]): Skill => ({
  id: 'wind-down',
  name: 'Evening wind-down',
  applies: "When the person's day sounded heavy, in the evening",
  status,
  text: WIND_DOWN_TEXT,
  record
});

const facts = (rows: [string, string][]): AboutFact[] => rows.map(([group, text], i) => ({ id: `f${i + 1}`, group, text }));

export function mockKnowledge(now: number): Record<string, Knowledge> {
  const ago = (days: number) => now - days * DAY;
  const ahead = (days: number) => now + days * DAY;
  return {
    karim: {
      facts: facts([
        ['Work', 'Works as a civil engineer at a consulting firm'],
        ['Work', 'Works from home on Sundays and Thursdays'],
        ['Work', 'Is looking for a new job since the autumn'],
        ['Family', 'Married to Nadia; their daughter is Yara, 12'],
        ['Family', 'His mother lives in Alexandria and he calls her on Fridays'],
        ['Health', 'Has a bad knee and stopped running'],
        ['Health', 'Tries to sleep before midnight'],
        ['Likes', 'Drinks his coffee without sugar'],
        ['Likes', 'Follows football, and watches every Al Ahly match'],
        ['Likes', 'Likes history podcasts on long drives'],
        ['How he talks', 'Short messages in the morning, longer ones at night'],
        ['How he talks', 'Jokes a lot; does not like being asked the same thing twice']
      ]),
      items: [
        { id: 'i1', what: 'A job interview at a design office', kind: 'coming', weight: 'major', date: ahead(3), lastSpoken: ago(0), until: ahead(10) },
        { id: 'i2', what: "Yara's blood test results", kind: 'happened', weight: 'major', date: ago(1), lastSpoken: ago(2), until: ahead(5), outcomeUnknown: true },
        { id: 'i3', what: 'The car is at the garage for its gearbox', kind: 'going_on', weight: 'normal', date: null, lastSpoken: ago(1), until: ahead(6) },
        { id: 'i4', what: "His mother's visit for the holidays", kind: 'coming', weight: 'normal', date: ahead(16), lastSpoken: ago(4), until: ahead(24) },
        { id: 'i5', what: 'Renewing the car insurance', kind: 'coming', weight: 'normal', date: ahead(8), lastSpoken: ago(6), until: ahead(9), hasReminder: true },
        { id: 'i6', what: 'Slept badly this week', kind: 'going_on', weight: 'minor', date: null, lastSpoken: ago(0), until: ahead(2) },
        { id: 'i7', what: 'Had dinner with old friends from university', kind: 'happened', weight: 'minor', date: ago(1), lastSpoken: ago(1), until: ahead(1) }
      ],
      skills: [
        {
          id: 'about-you',
          name: 'About you',
          applies: 'When Hiro wants to know the person better, or the person is telling about themselves',
          status: 'Knows 12 facts in 5 groups. 1 question open, 4 answered, 1 refused. Last asked Yesterday.',
          text: ABOUT_YOU_TEXT,
          record: [
            { id: 'a1', what: 'What do you do on a free weekend?', at: ago(1), ended: 'open' },
            { id: 'a2', what: 'How do you take your coffee?', at: ago(3), ended: 'answered' },
            { id: 'a3', what: 'What do you listen to when you drive?', at: ago(6), ended: 'answered' },
            { id: 'a4', what: 'How old are you?', at: ago(8), ended: 'refused' },
            { id: 'a5', what: 'Who do you call most in the family?', at: ago(11), ended: 'answered' },
            { id: 'a6', what: 'What is your work, exactly?', at: ago(15), ended: 'answered' }
          ]
        },
        windDown('Used 2 times. Last used 4 days ago, answered.', [
          { id: 'w1', what: 'What was the best ten minutes of today?', at: ago(4), ended: 'answered' },
          { id: 'w2', what: 'What are you watching tonight?', at: ago(9), ended: 'answered' }
        ])
      ]
    },
    nadia: {
      facts: facts([
        ['Work', 'Teaches Arabic at a secondary school'],
        ['Family', 'Married to Karim; their daughter is Yara, 12'],
        ['Likes', 'Reads novels before sleeping'],
        ['Likes', 'Walks every evening after dinner']
      ]),
      items: [
        { id: 'i1', what: 'Exams week at her school', kind: 'going_on', weight: 'normal', date: null, lastSpoken: ago(1), until: ahead(5) },
        { id: 'i2', what: "Yara's blood test results", kind: 'happened', weight: 'major', date: ago(1), lastSpoken: ago(1), until: ahead(5) }
      ],
      skills: [
        {
          id: 'about-you',
          name: 'About you',
          applies: 'When Hiro wants to know the person better, or the person is telling about themselves',
          status: 'Knows 4 facts in 3 groups. 1 question open, 1 answered. Last asked Today.',
          text: ABOUT_YOU_TEXT,
          record: [
            { id: 'a1', what: 'Which novel are you reading now?', at: ago(0), ended: 'open' },
            { id: 'a2', what: 'What do you teach?', at: ago(5), ended: 'answered' }
          ]
        },
        windDown('Used once. Last used 2 days ago, no answer.', [{ id: 'w1', what: 'Did the walk help tonight?', at: ago(2), ended: 'open' }])
      ]
    },
    yara: {
      facts: [],
      items: [],
      skills: [
        {
          id: 'about-you',
          name: 'About you',
          applies: 'When Hiro wants to know the person better, or the person is telling about themselves',
          status: 'Knows nothing yet. No question asked.',
          text: ABOUT_YOU_TEXT,
          record: []
        },
        windDown('Not used yet.', [])
      ]
    }
  };
}

/** The groups of a person's facts, in the order they first appear, each with its facts. */
export function groupFacts(list: AboutFact[]): { group: string; facts: AboutFact[] }[] {
  const out: { group: string; facts: AboutFact[] }[] = [];
  for (const f of list) {
    const g = out.find((x) => x.group === f.group);
    if (g) g.facts.push(f);
    else out.push({ group: f.group, facts: [f] });
  }
  return out;
}
