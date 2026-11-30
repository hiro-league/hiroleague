// After a core upgrade (Onboarding, phase 6): which of the core's needed items the wizard asks as new. Its own
// screens cover two (about you, the AI); while one of those is left it is the first open, which comes first. Once both
// are done, a needed item not done is the new version's: every needed item was done before. Pure.
import type { SetupItem } from '$lib/api/setup';

/** The items the wizard's own screens set: about you, then the AI providers and models. */
const OWN_SCREENS = new Set(['owner', 'ai']);

/** The core's new needed items, in its order; null while the first open isn't done. */
export function newCoreItems(items: SetupItem[]): SetupItem[] | null {
  const left = items.filter((i) => i.level === 'needed' && !i.done);
  if (left.some((i) => OWN_SCREENS.has(i.id))) return null;
  return left;
}
