// How Hiro's mouth moves through a subtitle's words (Hiro Row 1 - Body, phase 3). Each word comes with its sounds
// (IPA, read by eSpeak NG in the core, any language): each syllable, a run of vowel sounds, is one opening of the
// mouth, shaped by its vowel: wide open for "a", round for "o" and "u", wide and narrower for "e" and "i"; a syllable
// after "m", "b" or "p" starts from closed lips. The syllables are spread over the subtitle's time, with short pauses
// between words and longer ones at commas and full stops. With a voice, the voice's loudness sets how far the mouth
// opens, and this track gives only its shape. The same timing says when each word is said, so the subtitle can light
// the word being spoken: an estimate, for a voice that doesn't tell its words' times (speech-timeline.ts uses them).

/** One opening of the mouth: when (seconds from the subtitle's start), how long, how far, and its shape (-1 wide, 1
 *  round); `shut` starts it from closed lips. */
export type MouthBeat = { at: number; dur: number; open: number; round: number; shut: boolean };

/** One word of the subtitle, as written, and when it starts being said (seconds from the subtitle's start). */
export type SpokenWord = { text: string; at: number };

type Syllable = { open: number; round: number; shut: boolean };

/** A syllable's length is 1; the pauses, in the same units. */
const WORD_GAP = 0.3;
const COMMA_GAP = 1.2;
const STOP_GAP = 2;

/** A word whose sounds are unknown (the core away, a script eSpeak has no voice for) is one plain opening. */
const PLAIN: Syllable = { open: 0.55, round: 0, shut: false };

// IPA's vowels, by the mouth shape they make. Stress and length marks between them are skipped.
const OPEN = 'aɑɐæäʌɒ';
const ROUND_MID = 'oɔɵɞ';
const ROUND_CLOSE = 'uʊʉyʏøœ';
const MID = 'eɛəɘɜɚɝɤ';
const CLOSE = 'iɪɨɯ';
const VOWELS = OPEN + ROUND_MID + ROUND_CLOSE + MID + CLOSE;
const MARKS = 'ˈˌːˑ̃̆';

function shapeOf(vowel: string): { open: number; round: number } {
  if (OPEN.includes(vowel)) return { open: 1, round: 0 };
  if (ROUND_MID.includes(vowel)) return { open: 0.8, round: 1 };
  if (ROUND_CLOSE.includes(vowel)) return { open: 0.6, round: 1 };
  if (MID.includes(vowel)) return { open: 0.6, round: -0.6 };
  return { open: 0.5, round: -1 };
}

/** A word's syllables from its sounds (IPA): each run of vowels, with the sounds before it. A word with sounds but no
 *  vowel ("hmm"), or none known, is one syllable. */
export function syllablesOf(sounds: string): Syllable[] {
  const out: Syllable[] = [];
  let onset = '';
  let inVowel = false;
  for (const ch of sounds) {
    if (MARKS.includes(ch)) continue;
    if (VOWELS.includes(ch)) {
      if (!inVowel) out.push({ ...shapeOf(ch), shut: /[mbp]$/.test(onset) });
      inVowel = true;
      onset = '';
    } else {
      inVowel = false;
      onset += ch;
    }
  }
  return out.length ? out : [PLAIN];
}

/** The subtitle's words, as the page shows them and as they are sent for their sounds. */
export const wordsOf = (text: string) => text.split(/\s+/).filter(Boolean);

/** The mouth's beats for a subtitle's words, and when each word is said, spread over `seconds`. `sounds` holds each
 *  word's sounds in order; a word without them is one plain opening. */
export function speechTiming(
  text: string,
  seconds: number,
  sounds: readonly string[] = []
): { beats: MouthBeat[]; words: SpokenWord[] } {
  const tokens = wordsOf(text);
  if (!tokens.length || seconds <= 0) return { beats: [], words: [] };
  const perToken = tokens.map((token, i) => {
    const end = token.at(-1) ?? '';
    const gap = /[.!?…؟]/.test(end) ? STOP_GAP : /[,;:—–،؛]/.test(end) ? COMMA_GAP : WORD_GAP;
    // A sign alone ("—", an emoji) is a pause, not a word said.
    const said = /[\p{L}\p{N}]/u.test(token) ? (sounds[i] ? syllablesOf(sounds[i]) : [PLAIN]) : [];
    return { token, said, gap };
  });
  const total = perToken.reduce((sum, t) => sum + t.said.length + t.gap, 0);
  const step = seconds / total;
  const beats: MouthBeat[] = [];
  const words: SpokenWord[] = [];
  let at = 0;
  for (const t of perToken) {
    words.push({ text: t.token, at });
    for (const s of t.said) {
      beats.push({ at, dur: step, ...s });
      at += step;
    }
    at += t.gap * step;
  }
  return { beats, words };
}
