import { describe, expect, it } from 'vitest';
import EXPRESSIONS from './expressions.json';
import * as model from './expression.js';
import { DEFAULTS, FIELD, bothSides, changedFrom, sparse, usedVersion, valuesOf } from './expression.js';

// expression.js is plain JavaScript (typed when the face becomes its package): its shapes, as the tests read them.
type Values = Record<string, number | string>;
type Version = { id: string; by: string; values: Values };
type Entry = { name: string; uses: string; versions: Version[] };
const full = model.full as (values: Values) => Record<string, number> & { colour: string };
const atStrength = model.atStrength as (values: Values, strength: number, base: Values) => Record<string, number> & { colour: string };
const expressionsOf = model.expressionsOf as (file: unknown) => Entry[];

describe('the general expression', () => {
  it('blends from neutral by strength, its timing its own', () => {
    const values = full({ eyeH_L: 7, glow: 2, colour: '#FFFFFF', hold: 3 });
    const base = full({});
    expect(atStrength(values, 0, base).eyeH_L).toBe(base.eyeH_L);
    expect(atStrength(values, 1, base).eyeH_L).toBe(7);
    expect(atStrength(values, 0.5, base).glow).toBeCloseTo((base.glow + 2) / 2);
    expect(atStrength(values, 0, base).colour).toBe(base.colour.toUpperCase());
    expect(atStrength(values, 0, base).hold).toBe(3);
  });

  it('sets both sides from one key, and keeps only what differs from the starting values', () => {
    expect(bothSides({ eyeX: 9, glow: 1.2 })).toEqual({ eyeX_L: 9, eyeX_R: 9, glow: 1.2 });
    expect(sparse(full({ eyeX_L: 9, glow: DEFAULTS.glow }))).toEqual({ eyeX_L: 9 });
    expect([...changedFrom({ mouthY: -10 })]).toEqual(['mouthY']);
  });

  it('uses the version the file names, else Claude’s newest', () => {
    const versions = [
      { id: 'a', by: 'Claude', values: {} },
      { id: 'b', by: 'Michel', values: {} },
    ];
    expect(usedVersion({ uses: 'b', versions })?.id).toBe('b');
    expect(usedVersion({ uses: 'gone', versions })?.id).toBe('a');
    expect(valuesOf({ x: { versions } }, 'missing')).toBeNull();
  });
});

describe('expressions.json', () => {
  const all = expressionsOf(EXPRESSIONS);

  it('has the feelings the mind names and the face test shows', () => {
    const names = all.map((e) => e.name);
    for (const n of ['neutral', 'happy', 'concerned', 'surprised', 'sad', 'curious']) expect(names).toContain(n);
  });

  it('names only values the face knows, and a version Hiro uses for each expression', () => {
    for (const e of all) {
      expect(e.versions.some((v) => v.id === e.uses), e.name).toBe(true);
      for (const v of e.versions) for (const key of Object.keys(v.values)) expect(FIELD[key], `${e.name}: ${key}`).toBeDefined();
    }
  });
});
