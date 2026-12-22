// The Memories page's User data and Short-term tabs (Hiro Row 1 - Mind B): the person and the character picked, what
// that character knows about them from the core, the skill picked, and the fact, the group or the item open in its side panel. Every change goes to the core, which
// answers what Hiro knows after it.
import {
  correctFact,
  correctGroup,
  correctItem,
  getPersonMemory,
  listMemoryPeople,
  removeFact,
  removeItem,
  type AboutFactData,
  type AboutGroupData,
  type PersonMemoryData,
  type ShortItemData,
  type Who
} from '$lib/api/person-memory';
import { listCharacters } from '$lib/api/characters';
import { Action } from '$kit/state/action.svelte';
import { Draft } from '$kit/state/draft.svelte';
import { Resource } from '$kit/state/resource.svelte';
import { dayOf } from '$kit/format/time';
import { itemForm, type ItemForm } from './hiro-knows-model';
import {
  bySkill,
  factChange,
  factTo,
  groupChange,
  groupTo,
  skillFactForm,
  skillGroupForm,
  type SkillFactForm,
  type SkillGroupForm
} from './skill-facts-model';

export class HiroKnowsTabs {
  readonly people = new Resource(listMemoryPeople);
  /** The person picked; the family list's first until one is. */
  picked = $state('');
  readonly person = $derived(this.picked || (this.people.data?.people[0]?.person_id ?? ''));

  /** A person's memories are kept per character. The character picked; the house's default one until one is. */
  readonly characters = new Resource(() => listCharacters());
  pickedCharacter = $state('');
  readonly character = $derived.by(() => {
    const all = this.characters.data ?? [];
    return this.pickedCharacter || ((all.find((c) => c.is_default) ?? all[0])?.id ?? '');
  });
  readonly who = $derived<Who>({ person: this.person, character: this.character });

  readonly known = new Resource<PersonMemoryData | null>((signal) => {
    const who = this.who;
    return who.person && who.character ? getPersonMemory(who, signal) : Promise.resolve(null);
  });
  /** The facts, skill by skill. */
  readonly skills = $derived(this.known.data ? bySkill(this.known.data) : []);
  /** The skill picked; the first until one is, or once the one picked has gone. */
  pickedSkill = $state('');
  readonly skill = $derived(this.skills.find((s) => s.id === this.pickedSkill) ?? this.skills[0]);
  /** The house's day, which the days shown are told from ("Today", "Tomorrow"). */
  readonly now = $derived(this.known.data ? dayOf(this.known.data.today) : new Date());

  /** A fact open in its panel. */
  factOpen = $state(false);
  readonly fact: Draft<SkillFactForm | null> = new Draft<SkillFactForm | null>(null, {
    guard: false,
    save: async (f) => {
      if (f) this.known.set(await correctFact(this.who, f.id, factChange(f, this.fact.saved)));
    }
  });
  /** A group open in its panel, to rename it, move it to another skill or merge it into another. */
  groupOpen = $state(false);
  readonly group: Draft<SkillGroupForm | null> = new Draft<SkillGroupForm | null>(null, {
    guard: false,
    save: async (g) => {
      if (g) this.known.set(await correctGroup(this.who, g.id, groupChange(g, this.group.saved)));
    }
  });
  /** An item open in its panel. */
  itemOpen = $state(false);
  readonly item = new Draft<ItemForm | null>(null, {
    guard: false,
    save: async (i) => {
      if (!i) return;
      const { id, ...fields } = i;
      this.known.set(await correctItem(this.who, id, fields));
    }
  });
  /** A delete from a panel; what went wrong shows in that panel. */
  readonly removing = new Action();

  editFact = (fact: AboutFactData, group: AboutGroupData) => {
    this.fact.load(skillFactForm(fact, group), true);
    this.#opened(this.fact);
    this.factOpen = true;
  };

  editGroup = (group: AboutGroupData) => {
    this.group.load(skillGroupForm(group), true);
    this.#opened(this.group);
    this.groupOpen = true;
  };

  editItem = (item: ShortItemData) => {
    this.item.load(itemForm(item), true);
    this.#opened(this.item);
    this.itemOpen = true;
  };

  groupsOf = (skill: string) => this.skills.find((s) => s.id === skill)?.groups ?? [];

  /** Another skill picked in a fact's panel, or in a group's. */
  factToSkill = (id: string) => {
    const to = this.skills.find((s) => s.id === id);
    if (this.fact.value && this.fact.saved && to) this.fact.value = factTo(this.fact.value, this.fact.saved, to);
  };
  groupToSkill = (id: string) => {
    const to = this.skills.find((s) => s.id === id);
    if (this.group.value && to) this.group.value = groupTo(this.group.value, to);
  };

  saveFact = async () => {
    if (await this.fact.save()) this.factOpen = false;
  };

  saveGroup = async () => {
    if (await this.group.save()) this.groupOpen = false;
  };

  saveItem = async () => {
    if (await this.item.save()) this.itemOpen = false;
  };

  removeFact = async () => {
    const id = this.fact.value?.id;
    if (id === undefined) return;
    const answer = await this.removing.run(() => removeFact(this.who, id));
    if (answer) this.#removed(answer, () => (this.factOpen = false));
  };

  removeItem = async () => {
    const id = this.item.value?.id;
    if (id === undefined) return;
    const answer = await this.removing.run(() => removeItem(this.who, id));
    if (answer) this.#removed(answer, () => (this.itemOpen = false));
  };

  /** A panel opens with no word left of the last save or delete. */
  #opened(draft: { action: Action }) {
    draft.action.clear();
    this.removing.clear();
  }

  #removed(answer: PersonMemoryData, close: () => void) {
    this.known.set(answer);
    // What was open is gone: nothing of it is unsaved
    this.fact.undo();
    this.item.undo();
    close();
  }
}
