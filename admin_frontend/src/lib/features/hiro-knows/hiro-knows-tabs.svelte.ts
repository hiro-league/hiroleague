// The Memories page's About you and Short-term tabs (Hiro Row 1 - Mind B): the person picked, what Hiro knows about
// them from the core, and the fact, the group or the item open in its side panel. Every change goes to the core, which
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
  type ShortItemData
} from '$lib/api/person-memory';
import { Action } from '$kit/state/action.svelte';
import { Draft } from '$kit/state/draft.svelte';
import { Resource } from '$kit/state/resource.svelte';
import { dayOf } from '$kit/format/time';
import { factForm, groupChange, groupForm, itemForm, type FactForm, type GroupForm, type ItemForm } from './hiro-knows-model';

export class HiroKnowsTabs {
  readonly people = new Resource(listMemoryPeople);
  /** The person picked; the family list's first until one is. */
  picked = $state('');
  readonly person = $derived(this.picked || (this.people.data?.people[0]?.person_id ?? ''));

  readonly known = new Resource<PersonMemoryData | null>((signal) => {
    const person = this.person;
    return person ? getPersonMemory(person, signal) : Promise.resolve(null);
  });
  readonly groups = $derived(this.known.data?.groups ?? []);
  /** The house's day, which the days shown are told from ("Today", "Tomorrow"). */
  readonly now = $derived(this.known.data ? dayOf(this.known.data.today) : new Date());

  /** A fact open in its panel. */
  factOpen = $state(false);
  readonly fact = new Draft<FactForm | null>(null, {
    guard: false,
    save: async (f) => {
      if (f) this.known.set(await correctFact(this.person, f.id, f.text, f.group));
    }
  });
  /** A group open in its panel, to rename it or merge it into another. */
  groupOpen = $state(false);
  readonly group = new Draft<GroupForm | null>(null, {
    guard: false,
    save: async (g) => {
      const change = g && groupChange(g);
      if (g && change) this.known.set(await correctGroup(this.person, g.id, change));
    }
  });
  /** An item open in its panel. */
  itemOpen = $state(false);
  readonly item = new Draft<ItemForm | null>(null, {
    guard: false,
    save: async (i) => {
      if (!i) return;
      const { id, ...fields } = i;
      this.known.set(await correctItem(this.person, id, fields));
    }
  });
  /** A delete from a panel; what went wrong shows in that panel. */
  readonly removing = new Action();

  editFact = (fact: AboutFactData, group: AboutGroupData) => {
    this.fact.load(factForm(fact, group), true);
    this.#opened(this.fact);
    this.factOpen = true;
  };

  editGroup = (group: AboutGroupData) => {
    this.group.load(groupForm(group), true);
    this.#opened(this.group);
    this.groupOpen = true;
  };

  editItem = (item: ShortItemData) => {
    this.item.load(itemForm(item), true);
    this.#opened(this.item);
    this.itemOpen = true;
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
    const answer = await this.removing.run(() => removeFact(this.person, id));
    if (answer) this.#removed(answer, () => (this.factOpen = false));
  };

  removeItem = async () => {
    const id = this.item.value?.id;
    if (id === undefined) return;
    const answer = await this.removing.run(() => removeItem(this.person, id));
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
