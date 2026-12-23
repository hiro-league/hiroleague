// The Server tab's Install steps: the core's install steps, each checked now on this server (admin_svelte/routes/install_steps.py, the
// same tool as `hiro service steps`). Onboarding, phase 2.
import { api } from '$kit/api/client';

export type InstallStepState = 'done' | 'failed' | 'not_run' | 'skipped';

export interface InstallStep {
  id: string;
  number: number;
  title: string;
  state: InstallStepState;
  /** What was seen, in words. */
  detail: string;
  /** What to do: only when the step failed. */
  fix: string;
}

export type InstallSteps = { steps: InstallStep[] };

export const getInstallSteps = (signal?: AbortSignal) => api<InstallSteps>('install-steps', { signal });
