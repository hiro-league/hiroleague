// Permissions phase 3: whose each paired device is, and whose the next one will be. A device shows and writes only its
// person's conversations; a device several people use belongs to a person made for it (like "Hallway") on People.
import { listPeople, type Person } from '$lib/api/people';
import { setDevicePerson } from '$lib/api/devices';
import { KeyedAction } from '$kit/state/keyed-action.svelte';
import { Resource } from '$kit/state/resource.svelte';
import type { PickOption } from '$kit/ui/pick';
import { LIST_EVERY_MS } from '$lib/state/refresh';
import { adminSession } from '$lib/runtime/admin-session.svelte';
import { ownerOf, personOptions } from '../shared/device-people';

export class DeviceOwners {
  readonly #people = new Resource(listPeople, { every: LIST_EVERY_MS });
  #pairFor = $state('');
  /** Saving a device's person: one run per device, then the list read again. */
  readonly assign: KeyedAction;

  /** `reload` reads the devices again after a device's person is saved. */
  constructor(reload: () => unknown) {
    this.assign = new KeyedAction({ then: () => reload() });
  }

  get people(): readonly Person[] {
    return this.#people.data?.people ?? [];
  }

  /** Everyone a device may belong to. Ground B: only an owner pairs or gives a phone to someone else, so anyone else
   * picks only themself (the backend refuses the rest). */
  readonly options = $derived.by((): PickOption[] => {
    const me = adminSession.person;
    if (adminSession.owner || !me) return personOptions(this.people);
    return [{ value: me.person_id, label: me.name }];
  });

  /** A phone only an owner changes or removes: an owner's own (one with no person is the owner's). */
  locked = (personId: string): boolean =>
    !adminSession.owner &&
    (!personId || this.people.some((p) => p.person_id === personId && p.role_ids.includes('owner')));

  /** Save whose a device is. */
  pick = (deviceId: string, personId: string) =>
    void this.assign.run(deviceId, () => setDevicePerson(deviceId, personId));

  /** Who the next pairing code is for: the owner until another is picked; anyone else's own. */
  get pairFor(): string {
    if (!adminSession.owner) return adminSession.person?.person_id ?? '';
    return this.#pairFor || (ownerOf(this.people)?.person_id ?? '');
  }

  set pairFor(personId: string) {
    this.#pairFor = personId;
  }

  nameOf = (personId: string): string => this.people.find((p) => p.person_id === personId)?.name ?? '';
}
