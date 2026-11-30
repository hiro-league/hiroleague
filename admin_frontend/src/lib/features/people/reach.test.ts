import { describe, expect, it } from 'vitest';
import { featureOfKey, featureSummary, inRoleOrder, reachedTo, reachOf, setReach, toggled, withReaches } from './reach';

describe('reachOf', () => {
  it('reads the plain key as everyone, :own as their own', () => {
    const keys = new Set(['people.see', 'people.edit:own']);
    expect(reachOf(keys, 'people.see')).toBe('all');
    expect(reachOf(keys, 'people.edit')).toBe('own');
    expect(reachOf(keys, 'automations.see')).toBe('no');
  });
});

describe('setReach', () => {
  const rights = [
    { id: 'see', personal: true },
    { id: 'build', personal: true },
    { id: 'run', personal: true }
  ];

  it('raises see to the reach of the right granted', () => {
    expect(setReach(rights, {}, 'build', 'own')).toEqual({ see: 'own', build: 'own', run: 'no' });
    expect(setReach(rights, { see: 'own', build: 'own' }, 'run', 'all')).toEqual({ see: 'all', build: 'own', run: 'all' });
  });

  it('keeps see when it already reaches as far', () => {
    expect(setReach(rights, { see: 'all' }, 'build', 'own')).toEqual({ see: 'all', build: 'own', run: 'no' });
  });

  it('lowers every other right when see is lowered', () => {
    expect(setReach(rights, { see: 'all', build: 'all', run: 'own' }, 'see', 'own')).toEqual({ see: 'own', build: 'own', run: 'own' });
    expect(setReach(rights, { see: 'all', build: 'own' }, 'see', 'no')).toEqual({ see: 'no', build: 'no', run: 'no' });
  });

  it('leaves a feature without see alone', () => {
    expect(setReach([{ id: 'use', personal: true }], {}, 'use', 'own')).toEqual({ use: 'own' });
  });

  // A feature where only some rights are about people's things: what the core keeps, never a key it refuses.
  const mixed = [
    { id: 'see', personal: true },
    { id: 'add', personal: true },
    { id: 'grade', personal: false }
  ];

  it("drops a right that has no 'their own' when see becomes their own", () => {
    expect(setReach(mixed, { see: 'all', add: 'all', grade: 'all' }, 'see', 'own')).toEqual({
      see: 'own',
      add: 'own',
      grade: 'no'
    });
  });

  it("raises a see that isn't personal to everyone's", () => {
    const seeNotPersonal = [
      { id: 'see', personal: false },
      { id: 'edit', personal: true }
    ];
    expect(setReach(seeNotPersonal, {}, 'edit', 'own')).toEqual({ see: 'all', edit: 'own' });
  });
});

describe('featureSummary', () => {
  const rights = [
    { id: 'see', name: 'See' },
    { id: 'build', name: 'Build' }
  ];

  it('says nothing, everything, or each right with its reach', () => {
    expect(featureSummary(rights, {})).toBe('—');
    expect(featureSummary(rights, { see: 'all', build: 'all' })).toBe('Everything');
    expect(featureSummary(rights, { see: 'own', build: 'own' })).toBe('Everything, their own');
    expect(featureSummary(rights, { see: 'all', build: 'own' })).toBe('See, Build (their own)');
    expect(featureSummary(rights, { see: 'own' })).toBe('See (their own)');
  });
});

describe('withReaches', () => {
  it("replaces one feature's keys and keeps the others", () => {
    const keys = ['auto.see', 'auto.build:own', 'streams.see'];
    expect(withReaches(keys, 'auto', { see: 'own', build: 'all', run: 'no' })).toEqual([
      'streams.see',
      'auto.see:own',
      'auto.build'
    ]);
    expect(withReaches(keys, 'auto', { see: 'no', build: 'no' })).toEqual(['streams.see']);
  });

  it("keeps a nested feature's keys: logs beside logs.runs", () => {
    const keys = ['logs.see', 'logs.runs.see', 'logs.usage.see:own'];
    expect(withReaches(keys, 'logs', { see: 'no' })).toEqual(['logs.runs.see', 'logs.usage.see:own']);
    expect(withReaches(keys, 'logs.runs', { see: 'no' })).toEqual(['logs.see', 'logs.usage.see:own']);
  });
});

describe('featureOfKey', () => {
  it('is everything before the action, with or without :own', () => {
    expect(featureOfKey('logs.see')).toBe('logs');
    expect(featureOfKey('ai.providers.change')).toBe('ai.providers');
    expect(featureOfKey('conversations.see:own')).toBe('conversations');
  });
});

describe('inRoleOrder', () => {
  it('puts the roles in the roles order, owner first, once each', () => {
    expect(inRoleOrder(['kid', 'adult', 'owner', 'kid'], ['owner', 'adult', 'kid'])).toEqual(['owner', 'adult', 'kid']);
  });

  it('puts a role it does not know last', () => {
    expect(inRoleOrder(['gone', 'kid'], ['owner', 'adult', 'kid'])).toEqual(['kid', 'gone']);
  });
});

describe('toggled', () => {
  const logs = { id: 'logs', rights: [{ id: 'see', personal: false }, { id: 'delete', personal: false }] };

  it('adds See with any right of a feature that has one', () => {
    expect(toggled([], logs, 'delete', true).sort()).toEqual(['logs.delete', 'logs.see']);
  });

  it("unticking See takes the feature's other rights, and leaves a nested feature's alone", () => {
    expect(toggled(['logs.see', 'logs.delete', 'logs.runs.see'], logs, 'see', false)).toEqual(['logs.runs.see']);
  });
});

describe('reachedTo', () => {
  const study = { id: 'study', rights: [{ id: 'see', personal: true }, { id: 'change', personal: true }] };

  it("raises See with a right given for the person's own", () => {
    expect(reachedTo([], study, 'change', 'own').sort()).toEqual(['study.change:own', 'study.see:own']);
  });
});
