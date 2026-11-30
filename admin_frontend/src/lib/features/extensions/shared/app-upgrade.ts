// An app's upgrade sheet (Onboarding, phase 6): what's new, the upgrade's own steps, then what the new version adds:
// its new asks to approve and its needed settings not done, each step shown only when it has something. The same
// model as the setup sheet; the core keeps no list to compare: a needed item not done after an upgrade is the new
// version's, since every needed item was done before. Pure.
import type { SetupItem } from '$lib/api/setup';

export type UpgradeStepId = 'new' | 'upgrade' | 'approve' | 'settings';

const LABELS: Record<UpgradeStepId, string> = {
  new: "What's new",
  upgrade: 'Upgrade',
  approve: 'New asks',
  settings: 'New settings'
};

/** The sheet's steps: what's new when the package carries notes; the upgrade always; its new asks and its new needed
 * settings only once the new version runs and says it has some. */
export function upgradeSteps(has: { notes: boolean; asks: boolean; settings: boolean }): { id: UpgradeStepId; label: string }[] {
  const ids: UpgradeStepId[] = [...(has.notes ? (['new'] as const) : []), 'upgrade'];
  if (has.asks) ids.push('approve');
  if (has.settings) ids.push('settings');
  return ids.map((id) => ({ id, label: LABELS[id] }));
}

/** The new version's items: its needed ones not done (every needed item was done before the upgrade). */
export const newItems = (items: SetupItem[]): Set<string> =>
  new Set(items.filter((i) => i.level === 'needed' && !i.done).map((i) => i.id));
