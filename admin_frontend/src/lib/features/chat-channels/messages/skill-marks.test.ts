import { describe, expect, it } from 'vitest';
import { byHiro, endings, skillMarks } from './skill-marks';

describe('skillMarks', () => {
  it('reads the skills taken up and left, in their order', () => {
    const skills = [
      { skill: 'About you', did: 'left', why: 'They moved on', where: 'Weekends covered' },
      { skill: 'Media', did: 'took_up' }
    ];
    expect(skillMarks({ metadata: { skills } })).toEqual([
      { skill: 'About you', did: 'left', why: 'They moved on', where: 'Weekends covered' },
      { skill: 'Media', did: 'took_up', why: '', where: '' }
    ]);
  });

  it('tells the skills that ended by themselves from the ones Hiro took up or left, with a line for each reason', () => {
    const skills = [
      { skill: 'Media', did: 'took_up' },
      { skill: 'Media', did: 'quiet' },
      { skill: 'Cooking', did: 'off' },
      { skill: 'About you', did: 'quiet' }
    ];
    const marks = skillMarks({ metadata: { skills } });
    expect(endings(marks)).toEqual([
      'Media, About you ended · the conversation went quiet',
      'Cooking ended · switched off'
    ]);
    expect(byHiro(marks).map((m) => m.did)).toEqual(['took_up']);
    expect(endings([])).toEqual([]);
  });

  it('shows nothing for a message without marks, or with ones it cannot read', () => {
    expect(skillMarks({})).toEqual([]);
    expect(skillMarks({ metadata: { skills: 'Media' } })).toEqual([]);
    expect(skillMarks({ metadata: { skills: [null, { did: 'left' }, { skill: 'Media', did: 'sang' }] } })).toEqual([]);
  });
});
