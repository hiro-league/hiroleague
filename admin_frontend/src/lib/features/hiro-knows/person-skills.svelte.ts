// The Memories page's Skills tab (Hiro Row 1 - Mind B): Hiro's skills as they stand for the person and the
// character picked on the page, from the core, and the skill shown. It only reads.
import { getPersonSkills, type PersonSkillsData, type Who } from '$lib/api/person-memory';
import { Resource } from '$kit/state/resource.svelte';
import { shownSkill } from './skills-model';

export class PersonSkills {
  readonly known: Resource<PersonSkillsData | null>;
  /** The skill picked; the first until one is. */
  picked = $state('');
  readonly skills = $derived.by(() => this.known.data?.skills ?? []);
  readonly skill = $derived.by(() => shownSkill(this.skills, this.picked));

  /** `who`: the person and the character picked on the page. */
  constructor(who: () => Who) {
    this.known = new Resource<PersonSkillsData | null>((signal) => {
      const of = who();
      return of.person && of.character ? getPersonSkills(of, signal) : Promise.resolve(null);
    });
  }
}
