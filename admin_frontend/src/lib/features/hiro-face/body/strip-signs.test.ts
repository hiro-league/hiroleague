import { describe, expect, it } from 'vitest';
import { drawStripSign, signValues, STRIP_SIGN_DEFAULTS, STRIP_SIGNS } from './strip-signs.js';

// The face's strip: 86 dots by 9.
const strip = () => ({ cols: 86, rows: 9, values: new Float32Array(86 * 9) });
const lit = (s: ReturnType<typeof strip>) => s.values.filter((v) => v > 0).length;
const picture = (s: ReturnType<typeof strip>) => Array.from(s.values).join();
const drawn = (key: string, t: number, dy = 0) => {
  const s = strip();
  drawStripSign(s, signValues(key), t, dy);
  return s;
};

describe('signValues', () => {
  it('gives the version Hiro uses, whole', () => {
    const data = {
      no: {
        uses: 'no:2',
        versions: [
          { id: 'no:1', values: { text: 'NO' } },
          { id: 'no:2', values: { text: 'NOPE', hold: 5 } }
        ]
      }
    };
    expect(signValues('no', data)).toEqual({ ...STRIP_SIGN_DEFAULTS, text: 'NOPE', hold: 5 });
  });

  it('has none for a key the body does not have', () => {
    expect(signValues('fireworks')).toBeNull();
    expect(signValues('_about')).toBeNull();
  });

  it('has the six signs Michel picked first', () => {
    expect(STRIP_SIGNS).toEqual(expect.arrayContaining(['no', 'yes', 'love', 'wow', 'haha', 'hmm']));
  });
});

describe('drawStripSign', () => {
  it.each(STRIP_SIGNS)('draws %s once it is in place', (key) => {
    expect(lit(drawn(key, 2))).toBeGreaterThan(10);
  });

  it.each(STRIP_SIGNS)('keeps %s alive: it changes while it holds', (key) => {
    const seen = new Set<string>();
    for (let t = 0; t < 3; t += 0.05) seen.add(picture(drawn(key, t)));
    expect(seen.size).toBeGreaterThan(1);
  });

  it('rolls out of sight: moved a strip away, nothing shows', () => {
    for (const key of STRIP_SIGNS) {
      expect(lit(drawn(key, 2, 9))).toBe(0);
      expect(lit(drawn(key, 2, -10))).toBe(0);
    }
  });

  it('shows NO, NO, NO a word at a time', () => {
    const counts = [0.05, 0.35, 0.65].map((t) => lit(drawn('no', t)));
    expect(counts[0]).toBeLessThan(counts[1]);
    expect(counts[1]).toBeLessThan(counts[2]);
  });

  it('shows the dots of HMM... one by one', () => {
    const v = signValues('hmm');
    const counts = [0.1, 0.5, 0.9, 1.3].map((t) => {
      const s = strip();
      drawStripSign(s, v, t);
      return lit(s);
    });
    expect(counts).toEqual([...counts].sort((a, b) => a - b));
    expect(counts[3]).toBeGreaterThan(counts[0]);
  });

  it('draws a picture as its dots, centred', () => {
    const s = strip();
    drawStripSign(s, { ...STRIP_SIGN_DEFAULTS, look: 'picture', picture: ['#'] }, 1);
    expect(lit(s)).toBe(1);
    // one dot, middle row (4 from the top; the image runs bottom-up, so row 4 too), column 42 ((86 - 1) / 2, rounded down)
    expect(s.values[4 * 86 + 42]).toBe(1);
  });
});
