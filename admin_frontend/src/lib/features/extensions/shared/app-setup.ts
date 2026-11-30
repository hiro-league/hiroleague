// An app's setup sheet (Onboarding): its three steps (approve, its settings, who can use it), what each item sends
// when it is saved, and the words it shows for a role's rights in the app.
import type { AccessSource } from '$lib/api/people';
import type { SetupField, SetupItem, SetupValues } from '$lib/api/setup';
import { featureSummary, reachOf } from '$lib/features/people/reach';

export const STEPS = [
  { id: 'approve', label: 'Approve' },
  { id: 'settings', label: 'Settings' },
  { id: 'who', label: 'Who can use it' }
] as const;

export type StepId = (typeof STEPS)[number]['id'];

const PICKED = new Set(['choice', 'ai']);

/**
 * What an item sends when the settings are saved, or null when it sends nothing: one set on its own page, or an
 * optional or done one nobody touched that holds nothing new. A pick sends what is shown (its recommended one when untouched);
 * a field left empty sends nothing. `picked` is the fields' rule for what a pick shows (`setup/fields.valueOf`).
 */
export function toSend(
  item: SetupItem,
  typed: SetupValues,
  picked: (field: SetupField, values: SetupValues) => string
): SetupValues | null {
  if (!item.fields.length) return null;
  const out: SetupValues = {};
  for (const f of item.fields) {
    const v = PICKED.has(f.kind) ? picked(f, typed) : (typed[f.key] ?? '');
    if (v) out[f.key] = v;
  }
  const changed = item.fields.some((f) => (out[f.key] ?? '') !== (f.value ?? '') && (out[f.key] || typed[f.key] !== undefined));
  // Nothing new for an optional item, or one already done (CodeHiro's first repository, added before): nothing to send
  if ((item.level === 'optional' || item.done) && !changed) return null;
  return out;
}

/** What a role gets in the app, in a few words: "Everything", "No access", or each feature with its rights. */
export function rightsWords(source: AccessSource, keys: readonly string[]): string {
  const have = new Set(keys);
  const parts: string[] = [];
  let all = true;
  for (const f of source.features) {
    const reaches = Object.fromEntries(f.rights.map((r) => [r.id, reachOf(have, `${f.id}.${r.id}`)]));
    const words = featureSummary(f.rights, reaches);
    if (words === '—') all = false;
    else {
      if (f.rights.some((r) => reaches[r.id] === 'no')) all = false;
      parts.push(`${f.name}: ${words === 'Everything' ? f.rights.map((r) => r.name).join(', ') : words}`);
    }
  }
  if (!parts.length) return 'No access';
  return all ? 'Everything' : parts.join(' · ');
}
