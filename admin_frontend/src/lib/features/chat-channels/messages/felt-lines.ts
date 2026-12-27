// What Hiro felt and did with a message, for the line under it (Hiro Row 1 - Body): on the person's message Hiro's
// reaction to it, on Hiro's own message the reply's feeling, its sign and its action. Only what showed is there: a part
// that didn't show has no word here (the core keeps the reason on the message, under `not_shown`).
import type { ChatHistoryMessage } from '$lib/api/chat-channels';

/** One part: its name as it reads, how strong (a feeling only), and what it is, on hover. */
export type FeltLine = { key: FeltPart; value: string; strength: string; title: string };

export type FeltPart = 'feeling' | 'strip' | 'action';

/** The actions' and signs' everyday names; a key with none here is written as it is. */
const NAMES: Record<string, string> = {
  laughing: 'Laughing',
  crying: 'Crying',
  singing: 'Singing',
  whistling: 'Whistling',
  'falls-asleep': 'Falling asleep',
  'wakes-up': 'Waking up',
  'play-dead': 'Playing dead',
  'turns-off': 'Turning off',
  haha: 'Ha ha',
  yes: 'Thumbs up'
};

const WHEN: Record<string, string> = {
  before: 'before the words',
  during: 'during the words',
  after: 'after the words'
};

export function everydayName(key: string): string {
  const words = key.replaceAll('-', ' ');
  return NAMES[key] ?? words.charAt(0).toUpperCase() + words.slice(1);
}

const percent = (v: unknown): string =>
  typeof v === 'number' && Number.isFinite(v) ? `${Math.round(Math.min(1, Math.max(0, v)) * 100)}%` : '';

const record = (v: unknown): Record<string, unknown> | null =>
  v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : null;

/** What showed under a message: nothing for one that showed nothing, or that the core kept nothing about (an older
 *  one, a notice). */
export function feltLines(message: ChatHistoryMessage): FeltLine[] {
  const isUser = message.sender_type === 'user';
  const felt = record(message.metadata?.[isUser ? 'reaction' : 'expression']);
  if (!felt) return [];
  const lines: FeltLine[] = [];
  if (typeof felt.feeling === 'string') {
    const sure = percent(felt.probability);
    lines.push({
      key: 'feeling',
      value: everydayName(felt.feeling),
      strength: percent(felt.strength),
      title: `${isUser ? 'Reaction' : 'Feeling'}${sure && `, ${sure} sure`}`
    });
  }
  if (!isUser && typeof felt.strip === 'string') {
    lines.push({ key: 'strip', value: everydayName(felt.strip), strength: '', title: 'Sign' });
  }
  const action = record(felt.action);
  if (typeof action?.name === 'string') {
    const when = isUser ? 'before the reply' : (WHEN[String(action.when)] ?? '');
    lines.push({ key: 'action', value: everydayName(action.name), strength: '', title: `Action${when && `, ${when}`}` });
  }
  return lines;
}
