import { describe, expect, it } from 'vitest';
import { pauseClock, recordedLabel, recordedMs, resumeClock, startClock } from './recording-clock';

describe('the recording clock', () => {
  it('leaves the pauses out', () => {
    let c = startClock(1_000);
    expect(recordedMs(c, 4_000)).toBe(3_000);
    c = pauseClock(c, 4_000);
    expect(recordedMs(c, 60_000)).toBe(3_000);
    c = resumeClock(c, 60_000);
    expect(recordedMs(c, 62_000)).toBe(5_000);
    c = resumeClock(pauseClock(c, 62_000), 63_000);
    expect(recordedMs(c, 64_000)).toBe(6_000);
  });

  it('ignores a second pause and a resume with no pause', () => {
    const paused = pauseClock(startClock(0), 10);
    expect(pauseClock(paused, 20)).toEqual(paused);
    expect(resumeClock(startClock(0), 20)).toEqual(startClock(0));
  });

  it('says minutes and seconds', () => {
    expect([0, 8_900, 750_000].map(recordedLabel)).toEqual(['0:00', '0:08', '12:30']);
  });
});
