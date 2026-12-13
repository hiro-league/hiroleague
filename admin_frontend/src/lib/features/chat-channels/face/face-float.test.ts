import { describe, expect, it } from 'vitest';
import { FACE_MIN_W, FACE_RATIO, placeFloat } from './face-float';

describe('placeFloat', () => {
  it('starts at the bottom right, at the default size', () => {
    expect(placeFloat(null, 1920, 900)).toEqual({ x: 1920 - 240 - 16, y: 900 - 192 - 16, w: 240, h: 192 });
  });

  it('is smaller on a phone', () => {
    expect(placeFloat(null, 375, 812).w).toBe(150);
  });

  it('stays inside the window when the window shrinks', () => {
    const p = placeFloat({ x: 1700, y: 800, w: 240 }, 1000, 600);
    expect(p.x).toBe(1000 - 240);
    expect(p.y).toBe(600 - 240 * FACE_RATIO);
  });

  it('keeps its width between the smallest and the window', () => {
    expect(placeFloat({ x: 0, y: 0, w: 20 }, 1920, 900).w).toBe(FACE_MIN_W);
    expect(placeFloat({ x: 0, y: 0, w: 5000 }, 1920, 900).w).toBe(640);
    expect(placeFloat({ x: 0, y: 0, w: 500 }, 375, 812).w).toBe(375 - 32);
  });
});
