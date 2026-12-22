import { describe, expect, it } from 'vitest';
import {
  bySkill,
  factChange,
  factReady,
  factTo,
  groupChange,
  groupTo,
  skillChoices,
  skillFactForm,
  skillGroupForm,
  type SkillFactsData
} from './skill-facts-model';

const fact = (id: number, words: string) => ({
  id,
  fact: words,
  said_on: '2026-12-01',
  last_spoken_of: '2026-12-01',
  person_days: 1,
  hiro_first: '',
  hiro_last: '',
  hiro_days: 0
});
const about: SkillFactsData = {
  id: 'about_you',
  name: 'About you',
  state: 'on',
  groups: [
    { id: 1, name: 'Films', skill: 'about_you', facts: [fact(10, 'Loved Arrival')] },
    { id: 2, name: 'Work', skill: 'about_you', facts: [fact(11, 'Teaches Arabic')] }
  ]
};
const media: SkillFactsData = {
  id: 'media',
  name: 'Media',
  state: 'on',
  groups: [{ id: 3, name: 'films', skill: 'media', facts: [fact(12, 'Likes slow films')] }]
};
const gone: SkillFactsData = { id: 'garden', name: 'Garden', state: 'gone', groups: [] };

describe('what is known', () => {
  it('is shown skill by skill, one with nothing included', () => {
    const skills = [about, media, gone].map(({ id, name, state }) => ({ id, name, state }));
    expect(bySkill({ skills, groups: [...media.groups, ...about.groups] })).toEqual([about, media, gone]);
  });
});

describe('a fact moved to another skill', () => {
  const films = skillFactForm(about.groups[0].facts[0], about.groups[0]);
  const work = skillFactForm(about.groups[1].facts[0], about.groups[1]);
  it('goes in the group of the same name there', () => {
    expect(factTo(films, films, media)).toMatchObject({ skill: 'media', group: 'films', newGroup: '' });
  });
  it('else in a new one that keeps the name', () => {
    expect(factTo(work, work, media)).toMatchObject({ skill: 'media', group: '', newGroup: 'Work' });
  });
  it('goes back to its own group when its own skill is picked again', () => {
    expect(factTo(factTo(work, work, media), work, about)).toEqual(work);
  });
  it('is saved with its new skill and group, and its words alone name no skill', () => {
    expect(factChange(factTo(work, work, media), work)).toEqual({ text: 'Teaches Arabic', group: 'Work', skill: 'media' });
    expect(factChange({ ...work, text: 'Teaches French' }, work)).toEqual({ text: 'Teaches French', group: 'Work', skill: '' });
  });
  it('needs a group', () => {
    expect(factReady({ ...work, group: '', newGroup: ' ' })).toBe(false);
    expect(factReady(work)).toBe(true);
  });
});

describe('a group moved to another skill', () => {
  it('is merged into the group of the same name there', () => {
    expect(groupTo(skillGroupForm(about.groups[0]), media)).toMatchObject({ skill: 'media', into: '3' });
  });
  it('is saved as a merge, a move or a new name', () => {
    const saved = skillGroupForm(about.groups[1]);
    expect(groupChange({ ...saved, name: 'Job', into: '7' }, saved)).toEqual({ into: 7 });
    expect(groupChange(groupTo(saved, media), saved)).toEqual({ name: 'Work', skill: 'media' });
    expect(groupChange({ ...saved, name: '  Job ' }, saved)).toEqual({ name: 'Job', skill: '' });
  });
  it('else moves as it is', () => {
    expect(groupTo(skillGroupForm(about.groups[1]), media)).toMatchObject({ skill: 'media', into: '', name: 'Work' });
  });
});

describe('the skills to move to', () => {
  it('leave out one whose file is gone, unless it is there already', () => {
    expect(skillChoices([about, media, gone], 'about_you').map((c) => c.value)).toEqual(['about_you', 'media']);
    expect(skillChoices([about, media, gone], 'garden').map((c) => c.value)).toEqual(['about_you', 'media', 'garden']);
  });
});
