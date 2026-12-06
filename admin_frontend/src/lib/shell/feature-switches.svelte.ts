import { isFeatureActive } from './features';

/**
 * The features the owner switched off as a whole (`prefs.features.off`), as `/auth/me` gives them: the admin session
 * sets them at each check. A feature switched off is in nobody's menu, its tabs hide, Hiro gets none of its tools and
 * its background work stops (the core's `feature_on`).
 */
let off = $state<string[]>([]);

export function setFeaturesOff(ids: readonly string[]): void {
  off = [...ids];
}

/** The one check for a feature: the ledger has it active and the owner hasn't switched it off. */
export function isFeatureOn(feature: string): boolean {
  return isFeatureActive(feature) && !off.includes(feature);
}
