import { describe, expect, it } from 'vitest';
import { skillMarks, wentQuiet } from './skill-marks';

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

  it('tells the skills that ended with a quiet conversation from the ones Hiro took up or left', () => {
    const skills = [
      { skill: 'Media', did: 'took_up' },
      { skill: 'Media', did: 'quiet' },
      { skill: 'About you', did: 'quiet' }
    ];
    expect(wentQuiet(skillMarks({ metadata: { skills } }))).toEqual(['Media', 'About you']);
    expect(wentQuiet(skillMarks({}))).toEqual([]);
  });

  it('shows nothing for a message without marks, or with ones it cannot read', () => {
    expect(skillMarks({})).toEqual([]);
    expect(skillMarks({ metadata: { skills: 'Media' } })).toEqual([]);
    expect(skillMarks({ metadata: { skills: [null, { did: 'left' }, { skill: 'Media', did: 'sang' }] } })).toEqual([]);
  });
});
