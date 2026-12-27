// When each word of a message is said, in seconds of the message's own time: its voice's clock, or a reading clock when
// it has none. The face asks what is said at a moment, so a pause, a jump or another speed needs nothing worked out
// again.
//
// A voice is made in pieces, and the core keeps what each piece says and where it is in the sound: the words are spread
// inside their own piece, so an estimate can't drift past it, and the subtitles are the words really said (the voice
// leaves out links, marks and emoji). A voice kept without its pieces has its message's words spread over all of it.
// Pure, tested in speech-timeline.test.ts.
import { speechTiming, wordsOf, type MouthBeat, type SpokenWord } from './mouth-track';
import { retimed, subtitlesOf } from './subtitles';

/** What one piece of a voice says, and where it is in the sound (ms). */
export type SpokenPiece = { text: string; start_ms: number; end_ms: number };

/** One subtitle: its words and the mouth's beats for them, all in the message's own time (seconds). It stays up until
 *  the next one. */
export type SpokenLine = { n: number; start: number; words: SpokenWord[]; beats: MouthBeat[] };

export type SpeechTimeline = { lines: SpokenLine[]; end: number };

/** The voice's own sound tags ("<laugh>") are heard, not said. */
const SOUND_TAG = /<\/?[a-z][^<>]*>/gi;

/** The pieces a voice's metadata carries, in order; null when it has none that can be used. */
export function piecesOf(metadata: Record<string, unknown> | undefined): SpokenPiece[] | null {
  const kept = metadata?.pieces;
  if (!Array.isArray(kept)) return null;
  const pieces: SpokenPiece[] = [];
  let from = 0;
  for (const p of kept as Partial<SpokenPiece>[]) {
    const { text, start_ms: start, end_ms: end } = p ?? {};
    if (typeof text !== 'string' || typeof start !== 'number' || typeof end !== 'number') return null;
    if (start < from || end <= start) return null;
    from = end;
    const said = text.replace(SOUND_TAG, ' ').trim();
    if (said) pieces.push({ text: said, start_ms: start, end_ms: end });
  }
  return pieces.length ? pieces : null;
}

/** Every word shown, in order, however long the subtitles are: what the words' sounds are asked for. */
export const wordsSaid = (text: string, pieces: SpokenPiece[] | null): string[] =>
  (pieces ? pieces.map((p) => p.text) : [text]).flatMap((t) => subtitlesOf(t, Infinity)).flatMap((s) => wordsOf(s.text));

/** One subtitle spread over its own time. */
function lineOf(text: string, start: number, seconds: number, sounds: readonly string[]): SpokenLine {
  const { words, beats } = speechTiming(text, seconds, sounds);
  const moved = <T extends { at: number }>(x: T): T => ({ ...x, at: x.at + start });
  return { n: 0, start, words: words.map(moved), beats: beats.map(moved) };
}

/** A piece's subtitles, their words spread over the piece as one run: a cut between two of them is no pause. */
function linesOfPiece(piece: SpokenPiece, max: number, sounds: readonly string[]): SpokenLine[] {
  const texts = subtitlesOf(piece.text, max).map((s) => s.text);
  const all = texts.join(' ');
  // A piece ends with its last sound: the pause its full stop would make is after it, not in it
  const last = speechTiming(all, 1, sounds).beats.at(-1);
  const seconds = (piece.end_ms - piece.start_ms) / 1000 / (last ? last.at + last.dur : 1);
  const whole = lineOf(all, piece.start_ms / 1000, seconds, sounds);
  let w = 0;
  const cuts = texts.map((t) => whole.words.slice(w, (w += wordsOf(t).length)));
  return cuts.map((words, i) => {
    const start = words[0].at;
    const next = cuts[i + 1]?.[0].at ?? Infinity;
    return { n: 0, start, words, beats: whole.beats.filter((b) => b.at >= start && b.at < next) };
  });
}

/** A message's words in time. `sounds`: each word's sounds, in `wordsSaid`'s order (none yet: each word is one plain
 *  opening). `voiceSeconds`: its voice's length, or null to read it at a speaking pace. */
export function timelineOf(
  said: { text: string; pieces: SpokenPiece[] | null },
  max: number,
  sounds: readonly string[],
  voiceSeconds: number | null
): SpeechTimeline {
  let lines: SpokenLine[] = [];
  let end = voiceSeconds ?? 0;
  let w = 0;
  const soundsOf = (text: string) => sounds.slice(w, (w += wordsOf(text).length));
  if (said.pieces && voiceSeconds !== null) {
    lines = said.pieces.flatMap((p) => linesOfPiece(p, max, soundsOf(wordsSaid('', [p]).join(' '))));
  } else {
    const subs = subtitlesOf(said.text, max);
    let at = 0;
    lines = (voiceSeconds ? retimed(subs, voiceSeconds * 1000) : subs).map((s) => {
      const line = lineOf(s.text, at, s.ms / 1000, soundsOf(s.text));
      at += s.ms / 1000;
      return line;
    });
    end = voiceSeconds || at;
  }
  // The first is up from the start, before its first word is said
  return { lines: lines.map((l, n) => ({ ...l, n, start: n ? l.start : 0 })), end };
}

/** The subtitle up at a moment, or null when there are no words. */
export const lineAt = ({ lines }: SpeechTimeline, t: number): SpokenLine | null =>
  lines.findLast((l) => l.start <= t) ?? null;

/** Which of a subtitle's words is being said at a moment (-1 before its first). */
export const wordAt = (line: SpokenLine, t: number): number => line.words.findLastIndex((w) => w.at <= t);

/** The mouth's beats still to come in a subtitle at a moment, in real seconds from now at the speed played. */
export function beatsFrom(line: SpokenLine, t: number, rate: number): MouthBeat[] {
  return line.beats
    .filter((b) => b.at + b.dur > t)
    .map((b) => ({ ...b, at: (b.at - t) / rate, dur: b.dur / rate }));
}
