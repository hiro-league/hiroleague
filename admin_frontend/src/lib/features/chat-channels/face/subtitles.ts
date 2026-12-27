// Hiro Row 1 - Body, phase 3: a reply shown under Hiro's face as a film's subtitles, one sentence at a time. A sentence
// too long for the subtitle's lines is cut at its commas, then between words. Each part stays up for as long as it
// takes to say at a speaking pace, so the subtitles also time how long Hiro speaks a reply that has no voice.

/** One subtitle: its words and how long it stays up. */
export type Subtitle = { text: string; ms: number };

/** A speaking pace: about three words a second. */
const WORD_MS = 330;
/** No subtitle flashes by: even one word stays up this long. */
const MIN_MS = 1_500;

/** The reply's words without markdown's marks (bold, headings, code), links' addresses or emoji, which aren't said. A
 *  fix: a bare address was a subtitle of its own, though the voice never says it, and pushed the ones after it late. */
function plain(text: string): string {
  return text
    .replace(/[\p{Extended_Pictographic}\u200d\ufe0f]/gu, '')
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/<?(?:https?:\/\/|www\.)[^\s<>]+>?/gi, '')
    .replace(/[*_`#>~]+/g, '')
    .replace(/^\s*[-+]\s+/gm, '');
}

/** Cuts a sentence that is too long: at its commas (and semicolons, colons, dashes) first, then between words, each
 *  part at most `max` letters. */
function cut(sentence: string, max: number): string[] {
  if (sentence.length <= max) return [sentence];
  const parts: string[] = [];
  let line = '';
  const push = () => {
    if (line) parts.push(line);
    line = '';
  };
  for (const clause of sentence.split(/(?<=[,;:—–،؛])\s+/)) {
    if (line && `${line} ${clause}`.length <= max) {
      line = `${line} ${clause}`;
      continue;
    }
    if (clause.length <= max) {
      push();
      line = clause;
      continue;
    }
    // Too long for a line of its own: it carries on from the line so far ("In fact, they..."), cut between words.
    for (const word of clause.split(' ')) {
      if (line && `${line} ${word}`.length > max) push();
      line = line ? `${line} ${word}` : word;
    }
  }
  push();
  return parts;
}

const words = (text: string) => text.split(/\s+/).filter(Boolean).length;

/** The reply as subtitles: a sentence each (a line of its own counts as one), cut when longer than `max` letters. A
 *  full stop followed by a small letter ("e.g. today") ends no sentence. Arabic's question mark, comma and semicolon
 *  ("؟", "،", "؛") count as their English ones. */
export function subtitlesOf(text: string, max: number): Subtitle[] {
  const sentences = plain(text)
    .split(/\n+/)
    .flatMap((line) => line.split(/(?<=[.!?…؟])\s+(?![a-z])/))
    .map((s) => s.replace(/\s+/g, ' ').trim())
    .filter(Boolean);
  return sentences
    .flatMap((s) => cut(s, Math.max(12, max)))
    .map((t) => ({ text: t, ms: Math.max(MIN_MS, words(t) * WORD_MS) }));
}

/** How long a reply is spoken: all its subtitles, one after the other. */
export const spokenMs = (subtitles: Subtitle[]) => subtitles.reduce((sum, s) => sum + s.ms, 0);

/** The same subtitles stretched or squeezed to last `totalMs` (a voice's length), each keeping its share. */
export function retimed(subtitles: Subtitle[], totalMs: number): Subtitle[] {
  const now = spokenMs(subtitles);
  if (!now || totalMs <= 0) return subtitles;
  return subtitles.map((s) => ({ ...s, ms: (s.ms * totalMs) / now }));
}
