import { describe, expect, it } from 'vitest';
import { ACTIONS, KIND_DEFAULTS, actionFrame, actionPlan, actionSeconds, actionValues, powerScreen } from './actions.js';

// actions.js is plain JS: its plans and frames are one shape per kind, read here by the kind each test plays.
/* eslint-disable @typescript-eslint/no-explicit-any */
const plan = (v: any, strength: number, rand?: () => number): any => actionPlan(v, strength, rand);
const frame = (v: any, p: any, t: number): any => actionFrame(v, p, t);

const laugh = { kind: 'beats', ...KIND_DEFAULTS.beats };
const off = { kind: 'power', ...KIND_DEFAULTS.power };

describe('the actions file', () => {
  it('has laughing and turning off, each whole with its kind', () => {
    expect(ACTIONS).toEqual(expect.arrayContaining(['laughing', 'turns-off']));
    expect(actionValues('laughing')).toMatchObject({ kind: 'beats', strip: 'haha' });
    expect(actionValues('turns-off')).toMatchObject({ kind: 'power', comesOn: 'reverse' });
    expect(actionValues('juggling')).toBeNull();
    expect(actionValues('_about')).toBeNull();
  });
});

describe('laughing', () => {
  it('has fewer, smaller beats at low strength: a chuckle', () => {
    const big = plan(laugh, 1);
    const chuckle = plan(laugh, 0.25);
    expect(big.beats).toHaveLength(laugh.beats);
    expect(chuckle.beats.length).toBeLessThan(big.beats.length);
    expect(chuckle.beats[0].size).toBeLessThan(big.beats[0].size);
    expect(actionSeconds(laugh, 0.25)).toBeLessThan(actionSeconds(laugh, 1));
  });

  it('slows down and fades towards its end', () => {
    const { beats } = plan({ ...laugh, vary: 0 }, 1);
    const gap = (i: number) => beats[i + 1].at - beats[i].at;
    expect(gap(beats.length - 2)).toBeGreaterThan(gap(0));
    expect(beats.at(-1).size).toBeLessThan(beats[0].size);
  });

  it('is the same for the same random, and varies with it', () => {
    const seq = (seed: number) => {
      let x = seed;
      return () => (x = (x * 9301 + 49297) % 233280) / 233280;
    };
    expect(plan(laugh, 1, seq(1))).toEqual(plan(laugh, 1, seq(1)));
    expect(plan(laugh, 1, seq(1)).end).not.toEqual(plan(laugh, 1, seq(2)).end);
  });

  it('squeezes the eyes into arcs, opens the mouth on a beat, and is gone at its end', () => {
    const p = plan({ ...laugh, vary: 0 }, 1);
    const b = p.beats[1];
    const onBeat = frame(laugh, p, b.at + b.dur * 0.4);
    expect(onBeat.toward.lowBend_L[1]).toBeGreaterThan(0.5);
    expect(onBeat.mouth).toBeGreaterThan(0.3);
    expect(onBeat.pitch).toBeGreaterThan(laugh.tipBack * 0.5);
    expect(frame(laugh, p, p.end)).toBeNull();
    expect(frame(laugh, p, -0.1)).toBeNull();
  });
});

describe('turning off', () => {
  const p = plan(off, 1);

  it('squashes to a line, shrinks to a dot, stays dark, then comes back', () => {
    expect(frame(off, p, off.squash * 0.5).screen.sy).toBeGreaterThan(0);
    expect(frame(off, p, off.squash + off.shrink * 0.5).screen).toMatchObject({ sy: 0 });
    expect(frame(off, p, off.squash + off.shrink + 0.01).screen.dot).toBeGreaterThan(1);
    const dark = frame(off, p, p.offAt + off.stays / 2);
    expect(dark.screen).toMatchObject({ sx: 0, line: 0, dot: 0 });
    expect(dark.earsShare).toBe(0);
    expect(dark.stripShare).toBe(0);
    expect(dark.drop).toBeCloseTo(off.sinks);
    expect(frame(off, p, p.end - 0.06).screen.sy).toBeGreaterThan(0.9);
    expect(frame(off, p, p.end)).toBeNull();
  });

  it('does not change with strength', () => {
    expect(plan(off, 0.25)).toEqual(p);
  });

  it('draws a dark screen, a line and a dot from the face drawn', () => {
    const d = { cols: 9, rows: 5, values: new Float32Array(45).fill(0.5) };
    powerScreen(d, { sy: 0, sx: 0, line: 0, dot: 0, level: 1 });
    expect(Math.max(...d.values)).toBe(0);
    powerScreen(d, { sy: 0, sx: 1, line: 1.5, dot: 0, level: 1 });
    expect(d.values[2 * 9 + 0]).toBe(1.5);
    expect(d.values[0]).toBe(0);
    d.values.fill(0);
    powerScreen(d, { sy: 0, sx: 0, line: 0, dot: 2, level: 1 });
    expect(d.values[2 * 9 + 4]).toBe(2);
  });
});

describe('crying (sobs)', () => {
  const v: any = actionValues('crying');

  it('is a run of sobs that builds, sobs and settles, fewer at low strength', () => {
    expect(v?.kind).toBe('sobs');
    const full = plan(v, 1);
    const low = plan(v, 0.2);
    expect(full.beats.length).toBe(5);
    expect(low.beats.length).toBeLessThan(full.beats.length);
    expect(frame(v, full, full.end + 0.01)).toBeNull();
  });

  it('streams tears, turns the mouth down, hangs the head and dims the light while it lasts', () => {
    const p = plan(v, 1);
    const f = frame(v, p, p.beats[1].at + 0.1);
    expect(f.values.tears).toBeGreaterThan(0.5);
    expect(f.values.cornerUp_L).toBeLessThan(0);
    expect(f.toward.lidTilt_L[1]).toBeGreaterThan(0.5);
    expect(f.glow).toBeLessThan(0);
  });
});

describe('singing and whistling (song)', () => {
  it('opens the mouth on each note, sways, and sends music notes up; whistling puckers and looks up', () => {
    const sing: any = actionValues('singing');
    const p = plan(sing, 1);
    const f = frame(sing, p, p.beats[1].at + p.beats[1].dur * 0.5);
    expect(sing.kind).toBe('song');
    expect(f.mouth).toBeGreaterThan(0.3);
    expect(f.values.notes).toBeGreaterThan(0.5);
    const whistle: any = actionValues('whistling');
    const w = plan(whistle, 1);
    const g = frame(whistle, w, w.beats[2].at + w.beats[2].dur * 0.5);
    expect(g.values.mouthThick).toBeGreaterThan(0.5);
    expect(g.values.pupilY_L).toBeGreaterThan(0.5);
    expect(frame(sing, p, p.end + 0.01)).toBeNull();
  });
});

describe('falling asleep, waking up, playing dead (rest)', () => {
  it('goes down, stays, and comes back; waking up starts down; playing dead tips and hangs slack', () => {
    const sleep: any = actionValues('falls-asleep');
    const s = plan(sleep, 1);
    expect(frame(sleep, s, 0).toward.roundTop_L[1]).toBeLessThan(0.05);
    const down = frame(sleep, s, s.downAt + 1);
    expect(down.toward.roundTop_L[1]).toBeGreaterThan(0.9);
    expect(down.values.zzz).toBeGreaterThan(0.5);
    const wake: any = actionValues('wakes-up');
    expect(frame(wake, plan(wake, 1), 0).toward.roundTop_L[1]).toBeGreaterThan(0.9);
    const dead: any = actionValues('play-dead');
    const d = plan(dead, 1);
    const f = frame(dead, d, d.downAt + 0.5);
    expect(f.roll).toBeGreaterThan(10);
    expect(f.mouth).toBeGreaterThan(0.3);
    expect(f.values.zzz).toBe(0);
  });
});
