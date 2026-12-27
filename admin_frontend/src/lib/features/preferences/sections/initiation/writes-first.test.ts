import { describe, expect, it } from 'vitest';
import type { Person } from '$lib/api/people';
import { switchChanges, switchedOn } from './writes-first';

const person = (person_id: string, hiro_writes_first: boolean): Person => ({
  person_id,
  name: person_id,
  calls_them: '',
  whatsapp: '',
  whatsapp_reminders: true,
  hiro_writes_first,
  replies_with: '',
  role_id: 'adult',
  role_ids: ['adult'],
  sign_in: null,
  has_sign_in: false,
  created_at: '',
  updated_at: '',
  photo: ''
});

describe('whom Hiro may write to first', () => {
  const people = [person('michel', true), person('maro', false), person('yara', true)];

  it('lists the people switched on', () => {
    expect(switchedOn(people)).toEqual(['michel', 'yara']);
    expect(switchedOn([])).toEqual([]);
  });

  it('changes only the person whose toggle moved', () => {
    expect(switchChanges(people, ['michel', 'yara'])).toEqual([]);
    expect(switchChanges(people, ['michel', 'maro', 'yara'])).toEqual([{ person_id: 'maro', on: true }]);
    expect(switchChanges(people, ['yara'])).toEqual([{ person_id: 'michel', on: false }]);
  });

  it('ignores a pick that is nobody in the list', () => {
    expect(switchChanges(people, ['michel', 'yara', 'gone'])).toEqual([]);
  });
});
