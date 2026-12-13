// mockup (Hiro Row 1 - Body, phase 2): what Hiro is doing, worked out from the chat page's own state, and the mock
// feeling a reply carries until the mind names real ones (phase 3).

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

const MOCK_FEELINGS: readonly FaceFeeling['name'][] = ['happy', 'neutral', 'concerned', 'happy'];

/** Mock data: a feeling for a reply, the same one each time for the same message. */
export function mockFeeling(messageId: string): FaceFeeling {
  let h = 0;
  for (let i = 0; i < messageId.length; i++) h = (Math.imul(h, 31) + messageId.charCodeAt(i)) >>> 0;
  const name = MOCK_FEELINGS[h % MOCK_FEELINGS.length];
  const strength = 0.6 + ((h >>> 8) % 5) * 0.1;
  return { name, strength: name === 'neutral' ? 1 : Math.round(strength * 10) / 10 };
}
