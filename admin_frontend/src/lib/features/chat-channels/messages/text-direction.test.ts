import { describe, expect, it } from 'vitest';
import { itemDirection, textDirection } from './text-direction';

describe('textDirection', () => {
  it('reads plain text its own way', () => {
    expect(textDirection('الجو حلو النهارده')).toBe('rtl');
    expect(textDirection('The weather is nice today')).toBe('ltr');
  });

  it('judges an Arabic line by its words, not by the English name it starts with', () => {
    expect(textDirection('The Blue Kite: فيلم هادي عن ولد وطيارة ورق')).toBe('rtl');
  });

  it('keeps an English line with an Arabic word in it left to right', () => {
    expect(textDirection('تمام! Then we meet at the station and take the train')).toBe('ltr');
  });

  it('leaves links out', () => {
    expect(textDirection('شوف ده https://example.com/one/two/three/four')).toBe('rtl');
  });

  it('has no answer for an emoji, a number or nothing', () => {
    for (const t of ['😄', '12:30', '']) expect(textDirection(t)).toBeNull();
  });
});

describe('itemDirection', () => {
  it("follows its list, and stays its own way with no word of the list's", () => {
    expect(itemDirection('The Blue Kite: a film فيلم', 'rtl')).toBe('rtl');
    expect(itemDirection('The Blue Kite (2024)', 'rtl')).toBe('ltr');
    expect(itemDirection('7.8', 'rtl')).toBe('rtl');
  });
});
