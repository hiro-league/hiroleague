// What Hiro felt and did with a message, in words, for the stats under it (Hiro Row 1 - Body): on the person's message
// Hiro's reaction to it, on Hiro's own message the reply's feeling, its sign and its action. What didn't show says why:
// the core keeps the reason on the message under `not_shown`, apart from what the face reads.
import type { ChatHistoryMessage } from '$lib/api/chat-channels';

/** One line under a message: what it is about, what showed (or "None"), and the reason or the detail after it. */
export type FeltLine = { key: FeltPart; label: string; shown: boolean; value: string; detail: string; title: string };

export type FeltPart = 'feeling' | 'strip' | 'action';

/** Why a part didn't show, as the core keeps it (`domain/expression.py`, NOT_SHOWN_KEY). */
export type NotShown = { why?: unknown; name?: unknown; chance?: unknown; limit_s?: unknown };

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

/** Why a part didn't show, in words; '' for a reason this page doesn't know. */
export function reasonWords(reason: NotShown): string {
  const name = typeof reason.name === 'string' ? everydayName(reason.name).toLowerCase() : '';
  const chance = percent(reason.chance);
  switch (reason.why) {
    case 'off':
      return 'switched off';
    case 'character_off':
      return "this character's feelings are off";
    case 'unsure':
      return name && chance ? `${name}, only ${chance} sure` : 'too unsure';
    case 'lately':
      return name ? `${name} left out, one showed lately` : 'one showed lately';
    case 'none':
      return 'model chose none';
    case 'mind_none':
      return 'Hiro named none';
    case 'action_has_one':
      return 'comes with the action';
    case 'no_feeling':
      return 'no feeling to go with';
    case 'refused':
      return 'model gave no answer';
    case 'late':
      return name ? `${name}, too late to show` : 'too late to show';
    case 'time':
      return typeof reason.limit_s === 'number' ? `no answer within ${reason.limit_s} s` : 'no answer in time';
    case 'limit':
      return 'AI limit reached';
    case 'no_profile':
      return 'no decision profile set';
    case 'failed':
      return "model couldn't answer";
    case 'no_words':
      return 'no words to read';
    case 'plain':
      return "not in Hiro's own words";
    default:
      return '';
  }
}

const LABELS: Record<'user' | 'agent', Record<FeltPart, string>> = {
  user: { feeling: 'Reaction', strip: 'Sign', action: 'Action before the reply' },
  agent: { feeling: 'Feeling', strip: 'Sign', action: 'Action' }
};

/** The lines under a message: one for each part, shown or not. None for a message the core kept nothing about (an
 *  older one, a notice). When nothing showed for one reason, that is one line. */
export function feltLines(message: ChatHistoryMessage): FeltLine[] {
  const side = message.sender_type === 'user' ? 'user' : 'agent';
  const felt = record(message.metadata?.[side === 'user' ? 'reaction' : 'expression']);
  const missing = record(message.metadata?.not_shown);
  if (!felt && !missing) return [];
  const labels = LABELS[side];
  const parts: FeltPart[] = side === 'user' ? ['feeling', 'action'] : ['feeling', 'strip', 'action'];
  const lines: FeltLine[] = [];
  for (const key of parts) {
    const line = (shown: boolean, value: string, detail = '', title = '') =>
      lines.push({ key, label: labels[key], shown, value, detail, title });
    const action = record(felt?.action);
    if (key === 'feeling' && typeof felt?.feeling === 'string') {
      const strength = percent(felt.strength);
      const sure = percent(felt.probability);
      line(true, everydayName(felt.feeling), strength && `${strength} strong`, sure && `${sure} sure`);
    } else if (key === 'strip' && typeof felt?.strip === 'string') line(true, everydayName(felt.strip));
    else if (key === 'action' && typeof action?.name === 'string') {
      line(true, everydayName(action.name), side === 'agent' ? (WHEN[String(action.when)] ?? '') : '');
    } else {
      const reason = record(missing?.[key]);
      if (reason) line(false, 'None', reasonWords(reason));
    }
  }
  const reasons = new Set(lines.map((l) => l.detail));
  if (lines.length > 1 && !lines.some((l) => l.shown) && reasons.size === 1) {
    return [{ ...lines[0], label: side === 'user' ? 'Reaction and action' : 'Feeling, sign and action' }];
  }
  return lines;
}
