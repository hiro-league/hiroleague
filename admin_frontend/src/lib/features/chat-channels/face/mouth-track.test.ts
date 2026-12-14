import { describe, expect, it } from 'vitest';
import { speechTiming, syllablesOf } from './mouth-track';

describe('syllablesOf', () => {
  it('opens the mouth once per run of vowels, shaped by its vowel', () => {
    // "wonderful", as eSpeak says it
    expect(syllablesOf('wˈʌndɚfəl').map((s) => [s.open, s.round])).toEqual([
      [1, 0], // ʌ: wide open
      [0.6, -0.6], // ɚ
      [0.6, -0.6] // ə
    ]);
    // "news": one syllable, round (uː)
    expect(syllablesOf('nˈuːz')).toEqual([{ open: 0.6, round: 1, shut: false }]);
  });

  it('reads Arabic the same way: its sounds, not its letters', () => {
    // "kayfa" (كيف): a ... a, with the j between them
    expect(syllablesOf('kˈajfa')).toHaveLength(2);
  });

  it('starts a syllable after m, b or p from closed lips, and a diphthong is one syllable', () => {
    expect(syllablesOf('mˈɑːmɐ').map((s) => s.shut)).toEqual([true, true]);
    expect(syllablesOf('tˈuːzdeɪ')).toHaveLength(2); // Tues-day: eɪ is one
  });

  it('gives a word with no vowel sound one plain opening', () => {
    expect(syllablesOf('')).toHaveLength(1);
    expect(syllablesOf('ʃ')).toHaveLength(1);
  });
});

describe('speechTiming', () => {
  it('says when each word starts, after the pauses before it', () => {
    // one syllable each: hi 1 + comma 1.2, so 1 + stop 2, then no
    const { words } = speechTiming('Hi, so. No', 6.5, ['hˈaɪ', 'sˈoʊ', 'nˈoʊ']);
    expect(words.map((w) => [w.text, +w.at.toFixed(2)])).toEqual([
      ['Hi,', 0],
      ['so.', 2.2],
      ['No', 5.2]
    ]);
  });

  it("pauses at Arabic's comma and question mark too", () => {
    const { words } = speechTiming('مرحبا، كيف؟ حالك', 6.5, ['a', 'a', 'a']);
    expect(words.map((w) => +w.at.toFixed(2))).toEqual([0, 2.2, 5.2]);
  });

  it('times a word without its sounds as one plain opening, and a sign alone as a pause', () => {
    const { beats, words } = speechTiming('Hi — there', 3, []);
    expect(beats).toHaveLength(2);
    expect(words).toHaveLength(3);
  });

  it('gives nothing for no words or no time', () => {
    expect(speechTiming('   ', 2)).toEqual({ beats: [], words: [] });
    expect(speechTiming('hello', 0)).toEqual({ beats: [], words: [] });
  });
});
