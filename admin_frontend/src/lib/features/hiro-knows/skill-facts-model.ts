// The Memories page's User data tab, skill by skill (Hiro Harness - What Hiro has in mind, phase 2): what a fact's and a
// group's side panel edit, and what follows when the owner picks another skill there. A group belongs to one skill, and
// its name is used once within that skill.
import type { AboutFactData, AboutGroupData, FactChange, FactsSkillData, GroupChange, PersonMemoryData } from '$lib/api/person-memory';

/** What one skill knows about the person, in its groups. */
export type SkillFactsData = FactsSkillData & { groups: AboutGroupData[] };

export const STATE_LABEL: Record<FactsSkillData['state'], string> = { on: '', off: 'Switched off', gone: 'File removed' };

/** A fact open in its panel. `group` is a group's name in `skill`, '' for a new one, named `newGroup`. */
export type SkillFactForm = { id: number; text: string; skill: string; group: string; newGroup: string };
/** A group open in its panel: its skill, its name, and the id of the group it is merged into ('' for none). */
export type SkillGroupForm = { id: number; name: string; skill: string; into: string };

/** What is known about the person, skill by skill. */
export const bySkill = (known: Pick<PersonMemoryData, 'skills' | 'groups'>): SkillFactsData[] =>
  known.skills.map((s) => ({ ...s, groups: known.groups.filter((g) => g.skill === s.id) }));

export const factCount = (skill: SkillFactsData) => skill.groups.reduce((n, g) => n + g.facts.length, 0);

export const skillFactForm = (fact: AboutFactData, group: AboutGroupData): SkillFactForm => ({
  id: fact.id,
  text: fact.fact,
  skill: group.skill,
  group: group.name,
  newGroup: ''
});
export const skillGroupForm = (group: AboutGroupData): SkillGroupForm => ({ id: group.id, name: group.name, skill: group.skill, into: '' });

const named = (skill: SkillFactsData | undefined, name: string) =>
  skill?.groups.find((g) => g.name.toLowerCase() === name.trim().toLowerCase());

/** The skills something can move to: the ones that are there, and the one it is under. */
export const skillChoices = (skills: SkillFactsData[], current: string) =>
  skills.filter((s) => s.state !== 'gone' || s.id === current).map((s) => ({ value: s.id, label: s.name }));

/** The fact under another skill: in that skill's group of the same name, else in a new one that keeps the name. Back
 * under the skill it is saved in, it is in its own group again. */
export function factTo(form: SkillFactForm, saved: SkillFactForm, to: SkillFactsData): SkillFactForm {
  if (to.id === saved.skill) return { ...form, skill: to.id, group: saved.group, newGroup: '' };
  const same = named(to, saved.group);
  return { ...form, skill: to.id, group: same?.name ?? '', newGroup: same ? '' : saved.group };
}

/** The group under another skill: merged into that skill's group of the same name when it has one. */
export function groupTo(form: SkillGroupForm, to: SkillFactsData): SkillGroupForm {
  const same = named(to, form.name);
  return { ...form, skill: to.id, into: same && same.id !== form.id ? String(same.id) : '' };
}

/** Whether a panel's copy can be saved: it has its words and a group. */
export const factReady = (f: SkillFactForm | null) => !!f?.text.trim() && !!(f.group || f.newGroup.trim());
export const groupReady = (g: SkillGroupForm | null) => !!(g?.into || g?.name.trim());

const moved = (to: string, from: string | undefined) => (to === from ? '' : to);
/** What a panel's save asks for: a skill only when it is another one, since a skill whose file is gone takes nothing. */
export const factChange = (f: SkillFactForm, saved: SkillFactForm | null): FactChange => ({
  text: f.text,
  group: f.group || f.newGroup.trim(),
  skill: moved(f.skill, saved?.skill)
});
/** A merge when another group is picked, whatever the name says, else the group's name and skill. */
export const groupChange = (g: SkillGroupForm, saved: SkillGroupForm | null): GroupChange =>
  g.into ? { into: Number(g.into) } : { name: g.name.trim(), skill: moved(g.skill, saved?.skill) };
