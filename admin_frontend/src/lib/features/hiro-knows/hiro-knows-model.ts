// The Memories page's About you and Short-term tabs: the words for an item's kind and weight, the copies their side
// panels edit, and what a group's save asks for.
import { plural } from '$kit/format/number';
import type { AboutFactData, AboutGroupData, ItemKind, ItemWeight, OverState, ShortItemData, SpokenData } from '$lib/api/person-memory';

export const KIND_LABEL: Record<ItemKind, string> = { happened: 'Happened', coming: 'Coming', going_on: 'Going on' };
export const WEIGHT_LABEL: Record<ItemWeight, string> = { minor: 'Minor', normal: 'Normal', major: 'Major' };

/** How an item that is over ended, and the words for its day: "Closed Tue, Dec 8". */
export const OVER_LABEL: Record<OverState, string> = { closed: 'Closed', expired: 'Expired', left: 'Left' };
export const OVER_HELP: Record<OverState, string> = {
  closed: 'The person said it is over',
  expired: 'The day it stopped mattering passed',
  left: 'It left when short-term memory was full'
};

/** An item that is over, in a few words: "Closed Tue, Dec 8"; an expired one says its last day ("Expired after Dec 3"). */
export function overWords(state: OverState, ended: string, day: (d: string) => string): string {
  if (!ended) return OVER_LABEL[state];
  return state === 'expired' ? `Expired after ${day(ended)}` : `${OVER_LABEL[state]} ${day(ended)}`;
}

/** A fact open in its panel: its words and its group's name. */
export type FactForm = { id: number; text: string; group: string };
/** A group open in its panel: its new name, and the id of the group it is merged into ('' for none). */
export type GroupForm = { id: number; from: string; name: string; into: string };
/** An item open in its panel. */
export type ItemForm = Pick<ShortItemData, 'id' | 'what' | 'kind' | 'weight' | 'own_date' | 'matters_until'>;

export const factForm = (fact: AboutFactData, group: AboutGroupData): FactForm => ({ id: fact.id, text: fact.fact, group: group.name });
export const groupForm = (group: AboutGroupData): GroupForm => ({ id: group.id, from: group.name, name: group.name, into: '' });
export const itemForm = (i: ShortItemData): ItemForm => ({
  id: i.id,
  what: i.what,
  kind: i.kind,
  weight: i.weight,
  own_date: i.own_date,
  matters_until: i.matters_until
});

/** One voice's days on a remembered thing: "Tue, Dec 8" for one day, "3 days, Dec 1 to Dec 8", '—' for none. `day`
 * says a stored day (YYYY-MM-DD) as the page does. */
export function voiceWords(days: number, first: string, last: string, day: (d: string) => string): string {
  if (days <= 0 || !last) return '—';
  if (days === 1) return day(last);
  return `${plural(days, 'day')}, ${day(first || last)} to ${day(last)}`;
}

/** Both voices on a remembered thing, for its line: "Michel: Tue, Dec 8 · Hiro: —". */
export const spokenLine = (s: SpokenData, person: string, day: (d: string) => string) =>
  `${person}: ${voiceWords(s.person_days, s.said_on, s.last_spoken_of, day)} · Hiro: ${voiceWords(s.hiro_days, s.hiro_first, s.hiro_last, day)}`;

/** What a group's save asks for: a merge when another group is picked, else its new name; null when there is neither. */
export function groupChange(form: GroupForm): { into: number } | { name: string } | null {
  if (form.into) return { into: Number(form.into) };
  const name = form.name.trim();
  return name ? { name } : null;
}
