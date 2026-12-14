// What Hiro is doing, worked out from the chat page's own state (Hiro Row 1 - Body, phase 2), and the feeling a
// message of Hiro's carries, as the mind named it beside its words (phase 3).

export type FaceDoing = 'idle' | 'listening' | 'thinking' | 'speaking';

export type FaceFeeling = { name: 'neutral' | 'happy' | 'concerned'; strength: number };

export type PageState = {
  /** The composer holds words. */
  drafting: boolean;
  /** The microphone is recording. */
  recording: boolean;
  /** A reply is being made: from the send until the reply's row arrives. */
  agentTyping: boolean;
  /** A message's voice is playing. */
  voicePlaying: boolean;
  /** The newest reply is still being "read out": its reading time when it has no voice. */
  reading: boolean;
};

/** The design's states: speaking wins over thinking, thinking over listening. */
export function faceDoing(s: PageState): FaceDoing {
  if (s.voicePlaying || s.reading) return 'speaking';
  if (s.agentTyping) return 'thinking';
  if (s.drafting || s.recording) return 'listening';
  return 'idle';
}

/** How long a reply with no voice speaks: a reading pace, within bounds. */
export function readingMs(text: string): number {
  const words = text.trim().split(/\s+/).filter(Boolean).length;
  return Math.min(12_000, Math.max(1_800, words * 330));
}

/** The feelings Hiro's body has a pose for: a name outside them falls back to neutral. */
const BODY_FEELINGS: readonly FaceFeeling['name'][] = ['neutral', 'happy', 'concerned'];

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
