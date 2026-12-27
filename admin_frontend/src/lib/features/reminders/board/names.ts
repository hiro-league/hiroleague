// The people and the places the reminders name, for the two dropdowns that filter by them. Pure.
import type { Reminder } from '../reminders-model';

export type Naming = 'person' | 'place';

export interface Named {
  /** The name as it is compared: "Omar" and "omar " are one. */
  key: string;
  name: string;
  /** How many open reminders name it. */
  count: number;
}

const keyOf = (name: string) => name.trim().toLowerCase();

/** Whether a reminder names this person or place; '' is any. */
export const names = (r: Reminder, of: Naming, key: string): boolean => !key || keyOf(r[of]) === key;

/** Everyone, or everywhere, the open reminders name, in alphabetical order. The one picked stays listed when its last
 * reminder closes, so it can be let go. */
export function namedIn(reminders: readonly Reminder[], of: Naming, picked = ''): Named[] {
  const found = new Map<string, Named>();
  for (const r of reminders) {
    const key = keyOf(r[of]);
    if (!key) continue;
    const one = found.get(key) ?? { key, name: r[of].trim(), count: 0 };
    if (r.standing === 'open') one.count++;
    found.set(key, one);
  }
  return [...found.values()].filter((n) => n.count || n.key === picked).sort((a, b) => a.name.localeCompare(b.name));
}
