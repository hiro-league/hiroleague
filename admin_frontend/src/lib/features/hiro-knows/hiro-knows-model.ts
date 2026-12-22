// The Memories page's User data and Short-term tabs: the words for an item's kind and weight and for who spoke of a
// thing, and the copy an item's side panel edits. The facts' and groups' panels are skill-facts-model.ts's.
import { plural } from '$kit/format/number';
import type { ItemKind, ItemWeight, OverState, ShortItemData, SpokenData } from '$lib/api/person-memory';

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

/** An item open in its panel. */
export type ItemForm = Pick<ShortItemData, 'id' | 'what' | 'kind' | 'weight' | 'own_date' | 'matters_until'>;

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
