// What Hiro is doing, worked out from the chat page's own state (Hiro Row 1 - Body, phase 2), and the feeling a
// message of Hiro's carries, as the mind or the decision model named it (phase 3). Phase 10: a person's message carries
// Hiro's reaction to it under its own key, read the same way.

/** Where a message keeps what Hiro expresses: a message of Hiro's its own (`expression`), a person's message the
 *  reaction it got (`reaction`). */
export type ExpressionKey = 'expression' | 'reaction';

export type FaceDoing = 'idle' | 'listening' | 'thinking' | 'speaking';

/** A feeling of the body's (`hiro-face/body/feelings.js`: every expression in expressions.json) and its strength. */
export type FaceFeeling = {
  name: string;
  strength: number;
};

export type PageState = {
  /** The composer holds words. */
  drafting: boolean;
  /** The microphone is recording. */
  recording: boolean;
  /** A reply is being made: from the send until the reply's row arrives, and while its voice is made. */
  agentTyping: boolean;
  /** A message's voice is playing. */
  voicePlaying: boolean;
  /** The newest reply is still being "read out": while its subtitles show. */
  reading: boolean;
};

/** The design's states: speaking wins over thinking, thinking over listening. */
export function faceDoing(s: PageState): FaceDoing {
  if (s.voicePlaying || s.reading) return 'speaking';
  if (s.agentTyping) return 'thinking';
  if (s.drafting || s.recording) return 'listening';
  return 'idle';
}

/** What the strip on top of the head says: what Hiro is doing while it thinks or speaks, its name otherwise. */
export function stripText(doing: FaceDoing): string {
  if (doing === 'thinking') return 'Thinking';
  if (doing === 'speaking') return 'Talking';
  return 'I am Hiro';
}

/** A key of the strip's signs: a word or a symbol that goes with a reply. Which keys there are is the body's
 *  (`strip-signs.json`), so the page keeps no list of its own. */
export type StripSign = string;

/** The strip's sign a message carries (its `expression.strip`), or null: none, or a key the body doesn't draw. */
export function stripSignOf(metadata: Record<string, unknown> | undefined, known: readonly string[]): StripSign | null {
  const expression = metadata?.expression;
  if (!expression || typeof expression !== 'object') return null;
  const { strip } = expression as { strip?: unknown };
  return known.find((s) => s === strip) ?? null;
}

/** An action on the face (laughing, turning off...) that a message carries, and when it plays: before its words (at
 *  what the person said), during them, or after them (at its own words). Which keys there are is the body's
 *  (`actions.json`). */
export type FaceAction = { name: string; when: 'before' | 'during' | 'after'; strength: number };

const WHEN: readonly FaceAction['when'][] = ['before', 'during', 'after'];

/** The action a message carries (its `expression.action`), or null: none, or a key the body doesn't play. Its
 *  strength is the expression's; a `when` it doesn't know is before. */
export function actionOf(
  metadata: Record<string, unknown> | undefined,
  known: readonly string[],
  key: ExpressionKey = 'expression'
): FaceAction | null {
  const expression = metadata?.[key];
  if (!expression || typeof expression !== 'object') return null;
  const { action, strength } = expression as { action?: unknown; strength?: unknown };
  if (!action || typeof action !== 'object') return null;
  const { name, when } = action as { name?: unknown; when?: unknown };
  const found = known.find((k) => k === name);
  if (!found) return null;
  const level = typeof strength === 'number' && Number.isFinite(strength) ? Math.min(1, Math.max(0, strength)) : 1;
  return { name: found, when: WHEN.find((w) => w === when) ?? 'before', strength: level };
}

/** Whether a message's feeling is settled: it carries one, or why it shows none (`not_shown`). A reply whose feeling a
 *  model picks arrives before it, and the core adds either of them a moment later. */
export function expressionSettled(metadata: Record<string, unknown> | undefined): boolean {
  return Boolean(metadata?.expression || metadata?.not_shown);
}

/** Where a reply's words are when its feeling lands: not started, being said, or over. */
export type WordsNow = 'to come' | 'being said' | 'over';

/** When an action that landed after its reply plays: with its words still to come, as it was picked, except that
 *  nothing is held back for it; too late to come before them, during them; with the words over, at once. */
export function lateWhen(when: FaceAction['when'], words: WordsNow): 'during' | 'after' | 'now' {
  if (words === 'over') return 'now';
  return when === 'after' ? 'after' : 'during';
}

const AT_REST: FaceFeeling = { name: 'neutral', strength: 1 };

/** The feeling a message carries (its metadata's `expression`, kept by the core); at rest (neutral) for a message
 *  with none: the character's feelings off, plain words, or a name the body doesn't have. Which feelings there are
 *  is the body's (`known`: every expression it has), so the page keeps no list of its own. */
export function feelingOf(metadata: Record<string, unknown> | undefined, known: readonly string[]): FaceFeeling {
  return feelingIn(metadata, known) ?? AT_REST;
}

/** The feeling a message carries under `key`, or null when it carries none the body has: a reply whose feeling
 *  was switched off leaves the face as it is (on the reaction, fading), never at rest at once. */
export function feelingIn(
  metadata: Record<string, unknown> | undefined,
  known: readonly string[],
  key: ExpressionKey = 'expression'
): FaceFeeling | null {
  const expression = metadata?.[key];
  if (!expression || typeof expression !== 'object') return null;
  const { feeling, strength } = expression as { feeling?: unknown; strength?: unknown };
  const name = known.find((f) => f === feeling);
  if (!name) return null;
  const level = typeof strength === 'number' && Number.isFinite(strength) ? Math.min(1, Math.max(0, strength)) : 1;
  return { name, strength: level };
}
