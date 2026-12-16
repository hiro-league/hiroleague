// What Hiro is doing, worked out from the chat page's own state (Hiro Row 1 - Body, phase 2), and the feeling a
// message of Hiro's carries, as the mind named it beside its words (phase 3).

export type FaceDoing = 'idle' | 'listening' | 'thinking' | 'speaking';

// surprised, sad and curious are poses kept for the dev admin's face test until the plan's end: the mind names only
// the first three.
export type FaceFeeling = {
  name: 'neutral' | 'happy' | 'concerned' | 'surprised' | 'sad' | 'curious';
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

/** The feelings Hiro's body has a pose for: a name outside them falls back to neutral. */
const BODY_FEELINGS: readonly FaceFeeling['name'][] = ['neutral', 'happy', 'concerned', 'surprised', 'sad', 'curious'];

const AT_REST: FaceFeeling = { name: 'neutral', strength: 1 };

/** The feeling a message carries (its metadata's `expression`, kept by the core); at rest (neutral) for a message
 *  with none: the character's feelings off, plain words, or a name the body doesn't have. */
export function feelingOf(metadata: Record<string, unknown> | undefined): FaceFeeling {
  const expression = metadata?.expression;
  if (!expression || typeof expression !== 'object') return AT_REST;
  const { feeling, strength } = expression as { feeling?: unknown; strength?: unknown };
  const name = BODY_FEELINGS.find((f) => f === feeling);
  if (!name) return AT_REST;
  const level = typeof strength === 'number' && Number.isFinite(strength) ? Math.min(1, Math.max(0, strength)) : 1;
  return { name, strength: level };
}
