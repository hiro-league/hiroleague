// Whom Hiro may write to first (Hiro Row 1 - Mind B): the family list with each person's switch, and its save. The
// switch is the person's own setting, the owner's to change, so it is saved when it is toggled, not with the page's
// Save: the list is read again after each change, and the toggles show what the core kept.
import { listPeople, updatePerson, type Person } from '$lib/api/people';
import { KeyedAction } from '$kit/state/keyed-action.svelte';
import { Resource } from '$kit/state/resource.svelte';
import { adminSession } from '$lib/runtime/admin-session.svelte';
import { switchChanges, switchedOn } from './writes-first';

export class WritesFirst {
  // The family list is the owner's alone: anyone else is shown no toggles
  readonly #people = new Resource(() => (adminSession.owner ? listPeople() : Promise.resolve({ people: [], roles: [] })));
  readonly saving = new KeyedAction({ then: () => this.#people.reload() });

  get people(): readonly Person[] {
    return this.#people.data?.people ?? [];
  }

  /** The ids of the people switched on. */
  get on(): string[] {
    return switchedOn(this.people);
  }

  /** What went wrong reading the list or saving a switch. */
  get error(): string {
    const last = this.saving.last;
    return this.#people.error || (last?.error ? last.text : '');
  }

  /** The toggles' new picks: each switch that moved is saved. */
  pick = (picked: string[]) => {
    for (const change of switchChanges(this.people, picked)) {
      void this.saving.run(change.person_id, () => updatePerson(change.person_id, { hiro_writes_first: change.on }));
    }
  };
}
