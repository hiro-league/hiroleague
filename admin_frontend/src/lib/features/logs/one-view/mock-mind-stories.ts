// mockup (Hiro Row 1 - Mind A): the stories the plan adds, as the Stories tab will list and open them, from mock data:
// core.reminder_due (an event: a due reminder or a check-in, from the scheduler's wake-up to the message sent),
// core.reminder_look (a round: the reminder agent reads the reminders whose next look came), core.gate_review (a
// round: the gate judges again what it holds), and a chat turn whose new steps are the event hub and the gate. Same
// day and same reminders as the Events page's mock. The core's log store replaces it.
import { dateTime } from '$kit/format/time';
import type { BriefLogLine, LogStory, StoryListItem, StoryStepLine } from '$lib/api/logs';

export const MOCK_STORY_PREFIX = 'mock-mind-';
export const isMockStory = (id: string) => id.startsWith(MOCK_STORY_PREFIX);

type Line = [at: number, level: string, area: string, message: string, fields?: Record<string, string>];
type Step = [step: string, start: number, ms: number, parent?: string];

interface MockStory {
  item: Omit<StoryListItem, 'when'>;
  steps: Step[];
  lines: Line[];
}

/** The latest whole day, as the Events page's mock picks it: today once it is late in the evening, otherwise yesterday. */
function mockDay(now: number) {
  const d = new Date(now);
  const day = new Date(d.getFullYear(), d.getMonth(), d.getDate() - (d.getHours() >= 23 ? 0 : 1));
  return (h: number, m = 0, s = 0) => new Date(day.getFullYear(), day.getMonth(), day.getDate(), h, m, s).getTime() / 1000;
}

function stories(now: number): MockStory[] {
  const t = mockDay(now);
  const item = (
    id: string,
    kind: StoryListItem['kind'],
    name: string,
    label: string,
    title: string,
    at: number,
    took: number,
    { outcome = 'ok', sent = true }: { outcome?: string; sent?: boolean } = {}
  ) => ({
    story_id: MOCK_STORY_PREFIX + id,
    kind,
    name,
    label,
    title,
    source: 'server',
    timestamp: at,
    took_ms: took,
    outcome,
    problems: 0,
    sources: sent ? ['server', 'channel-whatsapp'] : ['server']
  });
  return [
    {
      item: item('due-bank', 'event', 'core.reminder_due', 'Reminder due', 'Call the bank when they open, Michel', t(9, 30), 1460),
      steps: [
        ['scheduler.wake', 0, 1],
        ['reminders.due', 1, 5],
        ['hub.route', 6, 2],
        ['gate.judge', 8, 3],
        ['delivery.word', 11, 1380],
        ['delivery.send', 1391, 60],
        ['delivery.save', 1451, 9]
      ],
      lines: [
        [t(9, 30), 'INFO', 'hirocli.runtime.scheduler', 'Wake-up ran', { for: 'reminder keeper', what: 'due: Call the bank when they open' }],
        [t(9, 30), 'INFO', 'hirocli.services.reminders', 'Due reminder sent to the hub', { reminder: 'Call the bank when they open', sending_id: 'snd_7f2a', follows_up: 'on' }],
        [t(9, 30), 'INFO', 'hirocli.runtime.hub', 'Event routed', { kind: 'due reminder', for: 'Michel', moment_chosen_by: 'person', route: 'delivery' }],
        [t(9, 30), 'INFO', 'hirocli.runtime.gate', 'Passed', { rule: 'A moment you chose' }],
        [t(9, 30, 1), 'INFO', 'hirocli.runtime.notify', 'Worded by the character', { character: 'Hiro', tokens: '480', cost: '$0.0004' }],
        [t(9, 30, 1), 'INFO', 'hirocli.runtime.notify', 'Sent', { channel: 'whatsapp', delivered: 'yes' }],
        [t(9, 30, 1), 'INFO', 'hirocli.runtime.notify', "Saved in Michel's conversation, started by Hiro", { sending_id: 'snd_7f2a' }]
      ]
    },
    {
      item: item('due-water', 'event', 'core.reminder_due', 'Reminder due', 'Drink water (check-in), Michel: held, then dropped', t(16), 5400008, { outcome: 'cancelled', sent: false }),
      steps: [
        ['reminders.checkin', 0, 5],
        ['hub.route', 5, 2],
        ['gate.judge', 7, 3]
      ],
      lines: [
        [t(16), 'INFO', 'hirocli.services.reminders', 'Check-in sent to the hub', { reminder: 'Drink water', worth_until: '5:00 PM', sending_id: 'snd_81c0' }],
        [t(16), 'INFO', 'hirocli.runtime.hub', 'Event routed', { kind: 'reminder check-in', for: 'Michel', moment_chosen_by: 'Hiro', route: 'delivery' }],
        [t(16), 'INFO', 'hirocli.runtime.gate', 'Held', { rule: 'Gap between messages Hiro starts', until: '5:30 PM' }],
        [t(17, 30), 'INFO', 'hirocli.runtime.gate', 'Dropped at a review', { rule: 'Lost its value', worth_until: '5:00 PM', review: 'core.gate_review' }]
      ]
    },
    {
      item: item('look-morning', 'round', 'core.reminder_look', 'Reminder look', 'Read 3 reminders: 2 check-ins set, 1 next look', t(10), 2400, { sent: false }),
      steps: [
        ['scheduler.wake', 0, 1],
        ['reminders.look', 1, 2399],
        ['reminders.agent', 20, 2310, 'reminders.look']
      ],
      lines: [
        [t(10), 'INFO', 'hirocli.runtime.scheduler', 'Wake-up ran', { for: 'reminder keeper', what: 'next looks' }],
        [t(10), 'INFO', 'hirocli.services.reminders', 'Next looks read', { reminders: '3', person: 'Michel' }],
        [t(10, 0, 2), 'INFO', 'hirocli.services.reminders.agent', 'Reminder agent answered', { profile: 'Reminder agent', tokens: '1,840', cost: '$0.0012' }],
        [t(10, 0, 2), 'INFO', 'hirocli.services.reminders', 'Renew the passport: nothing to say yet', { next_look: 'Mon, Jan 4, 10:00 AM' }],
        [t(10, 0, 2), 'INFO', 'hirocli.services.reminders', 'The test results: check-in set', { at: '1:10 PM' }],
        [t(10, 0, 2), 'INFO', 'hirocli.services.reminders', 'Drink water: check-in set', { at: '4:00 PM', worth_until: '5:00 PM' }]
      ]
    },
    {
      item: item('review-gap', 'round', 'core.gate_review', 'Gate review', 'Judged 1 held: passed 1', t(13, 30), 4, { sent: false }),
      steps: [
        ['scheduler.wake', 0, 1],
        ['gate.review', 1, 3]
      ],
      lines: [
        [t(13, 30), 'INFO', 'hirocli.runtime.scheduler', 'Wake-up ran', { for: 'permission gate', what: 'review: the gap ends' }],
        [t(13, 30), 'INFO', 'hirocli.runtime.gate', 'Review', { held: '1' }],
        [t(13, 30), 'INFO', 'hirocli.runtime.gate', 'The test results (check-in): passed', { story: 'core.reminder_due' }]
      ]
    },
    {
      item: item('turn-karim', 'conversation', 'core.chat_turn', 'Chat turn', 'Chat turn', t(21, 10), 2930),
      steps: [
        ['hub.route', 0, 2],
        ['gate.judge', 2, 1],
        ['agent.turn', 3, 2927],
        ['tool.reminders', 900, 1300, 'agent.turn']
      ],
      lines: [
        [t(21, 10), 'INFO', 'hirocli.runtime.hub', 'Event routed', { kind: "a person's message", from: 'Michel', route: 'conversation turn' }],
        [t(21, 10), 'INFO', 'hirocli.runtime.gate', 'Passed', { rule: 'A moment you chose' }],
        [t(21, 10, 1), 'INFO', 'hirocli.tools.reminders', 'Find', { person: 'Karim', found: '1' }],
        [t(21, 10, 2), 'INFO', 'hirocli.services.reminders.agent', 'Change', { reminder: 'Ask Karim for the book back', next_look: 'tomorrow, 6:00 PM' }],
        [t(21, 10, 3), 'INFO', 'hirocli.agent', 'Replied', { tokens: '2,060', cost: '$0.0020' }]
      ]
    }
  ];
}

const when = (seconds: number) => dateTime(seconds * 1000, { seconds: true });

/** The rows the Stories tab lists for the plan's stories, newest first. */
export function mockMindStoryRows(now: number = Date.now()): StoryListItem[] {
  return stories(now)
    .map((s) => ({ ...s.item, when: when(s.item.timestamp) }))
    .sort((a, b) => b.timestamp - a.timestamp);
}

/** One of the plan's stories, opened: its steps and its lines. */
export function mockMindStory(id: string, now: number = Date.now()): LogStory {
  const s = stories(now).find((x) => x.item.story_id === id) ?? stories(now)[0];
  const start = s.item.timestamp;
  const steps: StoryStepLine[] = s.steps.map(([step, startMs, ms, parent], i) => ({
    step,
    source: 'server',
    elapsed_ms: ms,
    outcome: 'ok',
    when: when(start + (startMs + ms) / 1000),
    timestamp: start + (startMs + ms) / 1000,
    step_id: `${id}-${i}`,
    parent_step: parent ? `${id}-${s.steps.findIndex((x) => x[0] === parent)}` : undefined
  }));
  // The story's named lines, as the logging foundation writes them: its start (its kind, no step) and its end (its
  // named step, with the outcome and how long it took).
  const named: Line[] = [
    [start, 'INFO', 'hirocli.runtime.stories', `${s.item.label} started`, { 'story.kind': s.item.kind, 'story.name': s.item.name }],
    ...s.lines,
    [
      start + s.item.took_ms / 1000,
      'INFO',
      'hirocli.runtime.stories',
      `${s.item.label} ended`,
      { 'story.kind': s.item.kind, step: s.item.name, outcome: s.item.outcome, elapsed_ms: String(s.item.took_ms) }
    ]
  ];
  const rows: BriefLogLine[] = named.map(([at, level, area, message, fields]) => ({
    when: when(at),
    timestamp: at,
    source: area.includes('notify') && message === 'Sent' ? 'channel-whatsapp' : 'server',
    level,
    area,
    message,
    fields,
    story_id: id
  }));
  return {
    story_id: id,
    kind: s.item.kind,
    name: s.item.name,
    label: s.item.label,
    title: s.item.title,
    sources: s.item.sources,
    started: when(start),
    took_ms: s.item.took_ms,
    problems: 0,
    steps,
    rows,
    truncated: false
  };
}
