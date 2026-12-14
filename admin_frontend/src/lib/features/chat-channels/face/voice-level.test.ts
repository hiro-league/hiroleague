import { describe, expect, it } from 'vitest';
import { loudness } from './voice-level';

describe('loudness', () => {
  it('is shut while the voice is silent', () => {
    expect(loudness(0, 0.2)).toBe(0);
    expect(loudness(0.005, 0.2)).toBe(0);
  });

  it('opens with the voice, fully at its loudest lately', () => {
    expect(loudness(0.2, 0.2)).toBe(1);
    expect(loudness(0.3, 0.2)).toBe(1);
    expect(loudness(0.105, 0.2)).toBeCloseTo(0.5);
  });
});
