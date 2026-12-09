// The Memories page's About you and Short-term tabs: the words for an item's kind and weight, the copies their side
// panels edit, and what a group's save asks for.
import type { AboutFactData, AboutGroupData, ItemKind, ItemWeight, ShortItemData } from '$lib/api/person-memory';

export const KIND_LABEL: Record<ItemKind, string> = { happened: 'Happened', coming: 'Coming', going_on: 'Going on' };
export const WEIGHT_LABEL: Record<ItemWeight, string> = { minor: 'Minor', normal: 'Normal', major: 'Major' };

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

/** What a group's save asks for: a merge when another group is picked, else its new name; null when there is neither. */
export function groupChange(form: GroupForm): { into: number } | { name: string } | null {
  if (form.into) return { into: Number(form.into) };
  const name = form.name.trim();
  return name ? { name } : null;
}
