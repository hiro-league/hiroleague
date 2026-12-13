import { describe, expect, it } from 'vitest';
import { endingOf, shownSkill } from './skills-model';

const skill = (id: string) => ({ id, name: id, when: '', status: '', text: '', built_in: true, record: [] });

describe('a record entry’s ending', () => {
  it('an entry with no ending is open', () => {
    expect(endingOf({ ended: '' })).toEqual({ label: 'Open', variant: 'warning' });
  });

  it('an ended entry reads in the skill’s own word', () => {
    expect(endingOf({ ended: 'answered' })).toEqual({ label: 'Answered', variant: 'secondary' });
    expect(endingOf({ ended: 'refused' })).toEqual({ label: 'Refused', variant: 'outline' });
    expect(endingOf({ ended: 'done tonight' })).toEqual({ label: 'Done tonight', variant: 'secondary' });
  });
});

describe('the skill shown', () => {
  it('is the one picked, or the first when it is not there', () => {
    const skills = [skill('about_you'), skill('wind_down')];
    expect(shownSkill(skills, 'wind_down')?.id).toBe('wind_down');
    expect(shownSkill(skills, 'gone')?.id).toBe('about_you');
    expect(shownSkill([], 'about_you')).toBeUndefined();
  });
});
