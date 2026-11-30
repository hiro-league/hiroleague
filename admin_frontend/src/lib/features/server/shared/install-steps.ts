// How each install step's state shows (lib/api/install-steps.ts): done, failed with what to do, or not part of it.
import type { DotTone } from '$kit/ui/status-dot.svelte';
import type { InstallStepState } from '$lib/api/install-steps';

export const STEP_TONE: Record<InstallStepState, DotTone> = {
  done: 'ok',
  failed: 'error',
  not_run: 'off',
  skipped: 'off'
};

/** A failed step's fix, then what to do once it is done here: check again (the backend's fix may end on a command,
 * with no full stop). */
export function fixLine(fix: string): string {
  const said = fix.trim();
  return `${said}${/[.!?]$/.test(said) ? '' : '.'} Then check again.`;
}
