// The core's install steps, as the backend's `install_steps` tool answers them (hirocli/install_steps.py, StepState):
// each one done, failed with what to do, or skipped (not part of this install). Onboarding, phase 2.
import type { DotTone } from '$kit/ui/status-dot.svelte';

export type InstallStepState = 'done' | 'failed' | 'not_run' | 'skipped';

export interface InstallStep {
  id: string;
  number: number;
  title: string;
  state: InstallStepState;
  detail: string;
  fix: string;
}

export const STEP_TONE: Record<InstallStepState, DotTone> = {
  done: 'ok',
  failed: 'error',
  not_run: 'off',
  skipped: 'off'
};

// mockup: the steps of a Windows install whose name doesn't answer yet, in the backend's own words; replaced by the
// tool's answer once Michel has reviewed the panel
export const MOCK_INSTALL_STEPS: InstallStep[] = [
  {
    id: 'service',
    number: 1,
    title: 'Service registered',
    state: 'done',
    detail: 'hiro is registered with Windows and starts at boot.',
    fix: ''
  },
  {
    id: 'started',
    number: 2,
    title: 'Hiro started',
    state: 'done',
    detail: 'Hiro runs, and its workspace is made.',
    fix: ''
  },
  {
    id: 'front_door',
    number: 3,
    title: 'Front door up',
    state: 'done',
    detail: 'The front door serves hiro.local on port 80.',
    fix: ''
  },
  {
    id: 'name',
    number: 4,
    title: 'Name announced',
    state: 'failed',
    detail: "hiro.local doesn't answer on this network.",
    fix:
      "Hiro answers for it on UDP 5353: check that the firewall rule 'Hiro League names (the core, UDP 5353)' is on, " +
      'and that no other program holds the name.'
  },
  {
    id: 'gateway',
    number: 5,
    title: 'Gateway started',
    state: 'done',
    detail: 'The gateway answers on port 18090.',
    fix: ''
  },
  {
    id: 'admin',
    number: 6,
    title: 'Admin answers',
    state: 'done',
    detail: 'The admin answers at http://localhost:18083.',
    fix: ''
  }
];
