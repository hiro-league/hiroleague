// mockup
// The Memories page's three Mind B tabs (About you, Short-term, Skills): the person picked, that person's mock facts
// and items, the fact, the group or the item open in the editing panel, and the skill shown. Edits change the page's
// own copy only; nothing is saved.
import { Draft } from '$kit/state/draft.svelte';
import { mockKnowledge, groupFacts, MOCK_PEOPLE, type AboutFact, type ShortItem } from './hiro-knows-mock';

export class HiroKnowsTabs {
  readonly now = Date.now();
  readonly people = MOCK_PEOPLE;
  person = $state(MOCK_PEOPLE[0].id);

  private all = $state(mockKnowledge(this.now));
  readonly known = $derived(this.all[this.person]);
  readonly groups = $derived(groupFacts(this.known.facts));
  readonly groupNames = $derived(this.groups.map((g) => g.group));
  /** The items the person spoke of most lately first. */
  readonly items = $derived([...this.known.items].sort((a, b) => b.lastSpoken - a.lastSpoken));

  /** The skill shown on the Skills tab; the person's first when the one picked is not theirs. */
  skillId = $state('');
  readonly skill = $derived(this.known.skills.find((s) => s.id === this.skillId) ?? this.known.skills[0]);

  /** A group open in the editing panel: its new name, and the group it is merged into ('' for none). */
  groupOpen = $state(false);
  readonly group = new Draft<{ from: string; name: string; into: string } | null>(null, {
    guard: false,
    save: (g) => {
      const to = g ? g.into || g.name.trim() : '';
      if (g && to) this.known.facts = this.known.facts.map((f) => (f.group === g.from ? { ...f, group: to } : f));
      this.groupOpen = false;
      return Promise.resolve();
    }
  });

  editGroup = (name: string) => {
    this.group.load({ from: name, name, into: '' }, true);
    this.groupOpen = true;
  };

  factOpen = $state(false);
  readonly fact = new Draft<AboutFact | null>(null, {
    guard: false,
    save: (f) => {
      if (f) this.known.facts = this.known.facts.map((x) => (x.id === f.id ? f : x));
      this.factOpen = false;
      return Promise.resolve();
    }
  });

  itemOpen = $state(false);
  readonly item = new Draft<ShortItem | null>(null, {
    guard: false,
    save: (i) => {
      if (i) this.known.items = this.known.items.map((x) => (x.id === i.id ? i : x));
      this.itemOpen = false;
      return Promise.resolve();
    }
  });

  editFact = (f: AboutFact) => {
    this.fact.load($state.snapshot(f), true);
    this.factOpen = true;
  };

  removeFact = () => {
    const id = this.fact.value?.id;
    this.known.facts = this.known.facts.filter((x) => x.id !== id);
    this.factOpen = false;
  };

  editItem = (i: ShortItem) => {
    this.item.load($state.snapshot(i), true);
    this.itemOpen = true;
  };

  removeItem = () => {
    const id = this.item.value?.id;
    this.known.items = this.known.items.filter((x) => x.id !== id);
    this.itemOpen = false;
  };
}
