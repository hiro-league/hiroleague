import { describe, expect, it } from 'vitest';
import { factForm, groupChange, groupForm, itemForm } from './hiro-knows-model';

const group = { id: 4, name: 'Work', facts: [{ id: 9, fact: 'Teaches Arabic', said_on: '2026-12-01' }] };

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
      own_date: '',
      matters_until: '2026-12-16',
      state: 'live' as const
    };
    expect(itemForm(item)).toEqual({ id: 3, what: 'A job interview', kind: 'coming', weight: 'major', own_date: '', matters_until: '2026-12-16' });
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
