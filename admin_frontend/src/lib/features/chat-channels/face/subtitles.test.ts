import { describe, expect, it } from 'vitest';
import { retimed, spokenMs, subtitlesOf } from './subtitles';

const texts = (text: string, max = 80) => subtitlesOf(text, max).map((s) => s.text);

describe('subtitlesOf', () => {
  it('shows one sentence at a time', () => {
    expect(texts("That's wonderful news! When do you start? I'm proud of you.")).toEqual([
      "That's wonderful news!",
      'When do you start?',
      "I'm proud of you."
    ]);
  });

  it('keeps a number or a short form whole, and a line of its own is a sentence', () => {
    expect(texts('It costs 3.5 dollars, e.g. today\nSee you')).toEqual(['It costs 3.5 dollars, e.g. today', 'See you']);
  });

  it('cuts a long sentence at its commas, then between words', () => {
    expect(texts('First part here, second part here, third part', 20)).toEqual([
      'First part here,',
      'second part here,',
      'third part'
    ]);
    expect(texts('one two three four five six seven', 14)).toEqual(['one two three', 'four five six', 'seven']);
  });

  it('carries a short start on with a long clause, rather than leaving it alone', () => {
    expect(texts('In fact, they went out on a long quest today', 24)).toEqual([
      'In fact, they went out',
      'on a long quest today'
    ]);
  });

  it('drops emoji, and a sentence of emoji alone', () => {
    expect(texts('Plot twist! 🕵️‍♂️✨ 🚗💨 They left.')).toEqual(['Plot twist!', 'They left.']);
  });

  it("reads Arabic's question mark and comma", () => {
    expect(texts('كيف حالك؟ أنا بخير، شكرا')).toEqual(['كيف حالك؟', 'أنا بخير، شكرا']);
    expect(texts('أنا بخير، شكرا جزيلا لك', 16)).toEqual(['أنا بخير،', 'شكرا جزيلا لك']);
  });

  it("drops markdown's marks", () => {
    expect(texts('**Sure.** See [the list](http://x) below.\n- milk')).toEqual(['Sure.', 'See the list below.', 'milk']);
  });

  it("leaves a web address out, as the voice does", () => {
    expect(texts('Here it is:\nhttps://example.com/watch?v=a1\n\nEnjoy it. See www.example.com/menu too.')).toEqual([
      'Here it is:',
      'Enjoy it.',
      'See too.'
    ]);
  });

  it('keeps each up for its words at a speaking pace, never less than a moment', () => {
    const s = subtitlesOf('Hi. One two three four five six seven eight nine ten.', 80);
    expect(s.map((x) => x.ms)).toEqual([1500, 3300]);
    expect(spokenMs(s)).toBe(4800);
    expect(subtitlesOf('   ', 80)).toEqual([]);
  });
});

describe('retimed', () => {
  it("lasts the voice's length, each subtitle keeping its share", () => {
    const s = retimed(
      [
        { text: 'a', ms: 1000 },
        { text: 'b', ms: 3000 }
      ],
      8000
    );
    expect(s.map((x) => x.ms)).toEqual([2000, 6000]);
    expect(retimed([], 8000)).toEqual([]);
  });
});
