import type { WorkspacePreferences } from '$lib/api/preferences';
import { featureLabel } from '$lib/shell/features';

/** A `gated` field's predicate: the owner switched this feature off as a whole in the draft (General → Features). */
export const switchedOff =
  (feature: string) =>
  (d: WorkspacePreferences): boolean =>
    (d.features?.off ?? []).includes(feature);

/** The banner over a feature's settings while it is switched off. */
export const switchedOffBanner = (feature: string): string =>
  `${featureLabel(feature)}: switched off in General → Features.`;
