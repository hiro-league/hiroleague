// What a character knows about a person (Hiro Row 1 - Mind B): the facts, skill by skill, and short-term memory, read and corrected
// on the Memories page. `who` names the person (their id in the family list) and the character (its id). Answered by the core (admin_svelte/routes/person_memory.py); the shapes follow its *Out models.
// Every day is the house's, as YYYY-MM-DD.
import { api } from '$kit/api/client';

export type MemoryPersonData = { person_id: string; name: string };
export type MemoryPeopleData = { people: MemoryPersonData[] };

/** Who spoke of a remembered thing, each voice's first day, last day and count of days (0: never). The person's first
 * day is `said_on`. */
export type SpokenData = {
  said_on: string;
  last_spoken_of: string;
  person_days: number;
  hiro_first: string;
  hiro_last: string;
  hiro_days: number;
};

/** One lasting fact Hiro knows about a person. */
export type AboutFactData = { id: number; fact: string } & SpokenData;
/** One group of a person's facts, under one skill (its id), in its place in their list. */
export type AboutGroupData = { id: number; name: string; skill: string; facts: AboutFactData[] };
/** A skill facts are shown under. `off`: the owner switched it off. `gone`: its file was taken away, and its facts stay. */
export type FactsSkillData = { id: string; name: string; state: 'on' | 'off' | 'gone' };

export type ItemKind = 'happened' | 'coming' | 'going_on';
export type ItemWeight = 'minor' | 'normal' | 'major';

/** One thing on a person's mind. */
export type ShortItemData = SpokenData & {
  id: number;
  kind: ItemKind;
  what: string;
  weight: ItemWeight;
  /** Its own day, '' when it has none. */
  own_date: string;
  /** The day it stops mattering. */
  matters_until: string;
  /** "outcome_not_known": its own day passed and the person has not said how it went. An item that is over is
   * closed (the person said so), expired (its day passed) or left (past the size limit). */
  state: 'live' | 'outcome_not_known' | OverState;
  /** The day an item that is over ended; '' for one on the person's mind. */
  ended_on: string;
};

export type OverState = 'closed' | 'expired' | 'left';

export type PersonMemoryData = {
  person_id: string;
  name: string;
  character_id: string;
  /** The house's day the items' states were read on. */
  today: string;
  /** Every skill there is, About you first, then those whose file is gone and that still hold facts. */
  skills: FactsSkillData[];
  groups: AboutGroupData[];
  items: ShortItemData[];
  /** The items that are over, the last ended first: kept a while to be seen, never read in a turn. */
  over: ShortItemData[];
};

/** An item's fields as a save sends them. */
export type ItemFields = Pick<ShortItemData, 'what' | 'kind' | 'weight' | 'own_date' | 'matters_until'>;

/** Whose memories, and which character's. */
export type Who = { person: string; character: string };

const of = (who: Who) => `?person=${encodeURIComponent(who.person)}&character=${encodeURIComponent(who.character)}`;

export const listMemoryPeople = (signal?: AbortSignal) => api<MemoryPeopleData>('person-memory/people', { signal });
export const getPersonMemory = (who: Who, signal?: AbortSignal) => api<PersonMemoryData>(`person-memory${of(who)}`, { signal });

// Each change answers what Hiro knows after it
/** A fact's words, the skill it is under and its group there ('' for the skill keeps its own). */
export type FactChange = { text: string; group: string; skill: string };
export const correctFact = (who: Who, id: number, change: FactChange) =>
  api<PersonMemoryData>(`person-memory/facts/${id}`, { method: 'PUT', body: { ...who, ...change } });
export const removeFact = (who: Who, id: number) => api<PersonMemoryData>(`person-memory/facts/${id}${of(who)}`, { method: 'DELETE' });
/** A group's name and skill ('' for the skill keeps its own), or with `into` the group it is merged into. */
export type GroupChange = { name: string; skill: string } | { into: number };
export const correctGroup = (who: Who, id: number, change: GroupChange) =>
  api<PersonMemoryData>(`person-memory/groups/${id}`, { method: 'PUT', body: { ...who, ...change } });
export const correctItem = (who: Who, id: number, fields: ItemFields) =>
  api<PersonMemoryData>(`person-memory/items/${id}`, { method: 'PUT', body: { ...who, ...fields } });
export const removeItem = (who: Who, id: number) => api<PersonMemoryData>(`person-memory/items/${id}${of(who)}`, { method: 'DELETE' });

/** One thing a skill did with a person: for About you, one question asked. */
export type SkillEntryData = {
  id: number;
  what: string;
  /** ISO, UTC. */
  started_at: string;
  /** '' while it is open, else how it ended in the skill's own word (answered, refused). */
  ended: string;
  ended_at: string;
};

/** One of Hiro's skills as it stands for a person. */
export type PersonSkillData = {
  id: string;
  name: string;
  /** When it applies: its index line. */
  when: string;
  /** The line code builds for this person; '' for a skill with no record. */
  status: string;
  text: string;
  built_in: boolean;
  /** The newest first. */
  record: SkillEntryData[];
};

export type PersonSkillsData = { person_id: string; name: string; character_id: string; skills: PersonSkillData[] };

export const getPersonSkills = (who: Who, signal?: AbortSignal) => api<PersonSkillsData>(`person-memory/skills${of(who)}`, { signal });
