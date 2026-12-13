import { describe, expect, it } from 'vitest';
import { factForm, groupChange, groupForm, itemForm, overWords, spokenLine, voiceWords } from './hiro-knows-model';

const never = { hiro_first: '', hiro_last: '', hiro_days: 0 };
const group = {
  id: 4,
  name: 'Work',
  facts: [{ id: 9, fact: 'Teaches Arabic', said_on: '2026-12-01', last_spoken_of: '2026-12-01', person_days: 1, ...never }]
};

describe('an item that is over', () => {
  const day = (d: string) => `<${d}>`;
  it('says how it ended and its day', () => {
    expect(overWords('closed', '2026-12-08', day)).toBe('Closed <2026-12-08>');
    expect(overWords('left', '2026-12-08', day)).toBe('Left <2026-12-08>');
  });
  it('an expired one says the last day it mattered', () => {
    expect(overWords('expired', '2026-12-03', day)).toBe('Expired after <2026-12-03>');
  });
  it('with no day, only how it ended', () => {
    expect(overWords('closed', '', day)).toBe('Closed');
  });
});

describe('the panels’ copies', () => {
  it('a fact is edited with its group’s name', () => {
    expect(factForm(group.facts[0], group)).toEqual({ id: 9, text: 'Teaches Arabic', group: 'Work' });
  });

  it('an item is edited without the days code sets', () => {
    const item = {
      id: 3,
      kind: 'coming' as const,
      what: 'A job interview',
      weight: 'major' as const,
      said_on: '2026-12-01',
      last_spoken_of: '2026-12-06',
      person_days: 2,
      ...never,
      own_date: '',
      matters_until: '2026-12-16',
      state: 'live' as const,
      ended_on: ''
    };
    expect(itemForm(item)).toEqual({ id: 3, what: 'A job interview', kind: 'coming', weight: 'major', own_date: '', matters_until: '2026-12-16' });
  });
});

describe('who spoke of a remembered thing', () => {
  const day = (d: string) => d.slice(5);

  it('one day is that day, several are their count and span, none is a dash', () => {
    expect(voiceWords(1, '2026-12-13', '2026-12-13', day)).toBe('12-13');
    expect(voiceWords(4, '2026-12-13', '2026-12-17', day)).toBe('4 days, 12-13 to 12-17');
    expect(voiceWords(0, '', '', day)).toBe('—');
  });

  it('a fact’s line names the person, then Hiro', () => {
    expect(spokenLine(group.facts[0], 'Sherif', day)).toBe('Sherif: 12-01 · Hiro: —');
  });
});

describe('a group’s save', () => {
  it('is a merge when another group is picked, whatever the name says', () => {
    expect(groupChange({ ...groupForm(group), name: 'Job', into: '7' })).toEqual({ into: 7 });
  });

  it('is a new name otherwise, trimmed', () => {
    expect(groupChange({ ...groupForm(group), name: '  Job ' })).toEqual({ name: 'Job' });
  });

  it('is nothing with no name and no group picked', () => {
    expect(groupChange({ ...groupForm(group), name: '  ' })).toBeNull();
  });
});
