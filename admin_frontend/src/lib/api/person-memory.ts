// What Hiro knows about a person (Hiro Row 1 - Mind B): About you and short-term memory, read and corrected on the
// Memories page. Answered by the core (admin_svelte/routes/person_memory.py); the shapes follow its *Out models.
// Every day is the house's, as YYYY-MM-DD.
import { api } from '$kit/api/client';

export type MemoryPersonData = { person_id: string; name: string };
export type MemoryPeopleData = { people: MemoryPersonData[] };

/** One lasting fact Hiro knows about a person. */
export type AboutFactData = { id: number; fact: string; said_on: string };
/** One group of a person's facts, in its place in their list. */
export type AboutGroupData = { id: number; name: string; facts: AboutFactData[] };

export type ItemKind = 'happened' | 'coming' | 'going_on';
export type ItemWeight = 'minor' | 'normal' | 'major';

/** One thing on a person's mind. */
export type ShortItemData = {
  id: number;
  kind: ItemKind;
  what: string;
  weight: ItemWeight;
  said_on: string;
  last_spoken_of: string;
  /** Its own day, '' when it has none. */
  own_date: string;
  /** The day it stops mattering. */
  matters_until: string;
  /** "outcome_not_known": its own day passed and the person has not said how it went. */
  state: 'live' | 'outcome_not_known';
};

export type PersonMemoryData = {
  person_id: string;
  name: string;
  character_id: string;
  /** The house's day the items' states were read on. */
  today: string;
  groups: AboutGroupData[];
  items: ShortItemData[];
};

/** An item's fields as a save sends them. */
export type ItemFields = Pick<ShortItemData, 'what' | 'kind' | 'weight' | 'own_date' | 'matters_until'>;

const of = (person: string) => `?person=${encodeURIComponent(person)}`;

export const listMemoryPeople = (signal?: AbortSignal) => api<MemoryPeopleData>('person-memory/people', { signal });
export const getPersonMemory = (person: string, signal?: AbortSignal) => api<PersonMemoryData>(`person-memory${of(person)}`, { signal });

// Each change answers what Hiro knows after it
export const correctFact = (person: string, id: number, text: string, group: string) =>
  api<PersonMemoryData>(`person-memory/facts/${id}`, { method: 'PUT', body: { person, text, group } });
export const removeFact = (person: string, id: number) => api<PersonMemoryData>(`person-memory/facts/${id}${of(person)}`, { method: 'DELETE' });
/** A group's new name, or with `into` the group it is merged into. */
export const correctGroup = (person: string, id: number, change: { name: string } | { into: number }) =>
  api<PersonMemoryData>(`person-memory/groups/${id}`, { method: 'PUT', body: { person, ...change } });
export const correctItem = (person: string, id: number, fields: ItemFields) =>
  api<PersonMemoryData>(`person-memory/items/${id}`, { method: 'PUT', body: { person, ...fields } });
export const removeItem = (person: string, id: number) => api<PersonMemoryData>(`person-memory/items/${id}${of(person)}`, { method: 'DELETE' });
