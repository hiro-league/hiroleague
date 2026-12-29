import type { WorkspacePreferences } from '$lib/api/preferences';

/** A `gated` field's predicate: the owner switched this feature off as a whole in the draft (its switch on Features). */
export const switchedOff =
  (feature: string) =>
  (d: WorkspacePreferences): boolean =>
    (d.features?.off ?? []).includes(feature);
