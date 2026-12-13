// Whom Hiro may write to first (Hiro Row 1 - Mind B): the owner's switch, person by person. Pure rules for the
// Settings card's toggles.
import type { Person } from '$lib/api/people';

/** The ids of the people switched on, in the list's order. */
export function switchedOn(people: readonly Person[]): string[] {
  return people.filter((p) => p.hiro_writes_first).map((p) => p.person_id);
}

/** What the toggles' new picks change: each person whose switch differs from what is kept, with its new value. */
export function switchChanges(people: readonly Person[], picked: readonly string[]): { person_id: string; on: boolean }[] {
  const now = new Set(picked);
  return people
    .filter((p) => p.hiro_writes_first !== now.has(p.person_id))
    .map((p) => ({ person_id: p.person_id, on: now.has(p.person_id) }));
}
