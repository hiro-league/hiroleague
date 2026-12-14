import { describe, expect, it } from 'vitest';
import { drawStripText, textColumns } from './strip-text.js';

const strip = (cols: number, rows = 9) => ({ cols, rows, values: new Float32Array(cols * rows) });

describe('textColumns', () => {
  it('trims letters and puts one dot between them', () => {
    // I is one column wide trimmed (3 lit columns of its 5: 0x41, 0x7f, 0x41), then a space of 3
    expect(textColumns('I ')).toEqual([0x41, 0x7f, 0x41, 0, 0, 0]);
    expect(textColumns('HI')).toEqual([0x7f, 0x08, 0x08, 0x08, 0x7f, 0, 0x41, 0x7f, 0x41]);
  });

  it('reads lower case as capitals and skips what it has no letter for', () => {
    expect(textColumns('hi~')).toEqual(textColumns('HI'));
  });
});

describe('drawStripText', () => {
  it('centres text that fits, its top row one dot under the strip top', () => {
    const s = strip(20);
    drawStripText(s, textColumns('I'), 0);
    // the middle column of I lights all 7 rows; the image runs bottom-up, so row 7 is the top lit row
    const lit = [...Array(9).keys()].filter((j) => s.values[j * 20 + 9] === 1);
    expect(lit).toEqual([1, 2, 3, 4, 5, 6, 7]);
  });

  it('scrolls text wider than the strip', () => {
    const a = strip(6);
    const b = strip(6);
    const cols = textColumns('HIRO');
    drawStripText(a, cols, 0);
    drawStripText(b, cols, 1);
    expect([...a.values]).not.toEqual([...b.values]);
  });

  it('moves the text down by dy, drops the rows that leave the strip, and can draw over what is there', () => {
    const s = strip(20);
    drawStripText(s, textColumns('I'), 0, 4);
    // four rows lower: the top lit row is 3, and the three rows below the bottom are gone
    const lit = [...Array(9).keys()].filter((j) => s.values[j * 20 + 9] === 1);
    expect(lit).toEqual([0, 1, 2, 3]);
    drawStripText(s, textColumns('I'), 0, -6, false);
    // six rows higher, over the first: its bottom row (the strip's top) joins the rows already lit
    expect(s.values[8 * 20 + 9]).toBe(1);
    expect(s.values[0 * 20 + 9]).toBe(1);
  });
});
