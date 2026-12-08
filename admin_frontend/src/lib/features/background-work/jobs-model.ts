// The Background work page (Hiro Row 1 - Ground B, phase 10): the job table's jobs, by the feature that added them,
// and the journey every job follows. Pure: the page's controller (background-work-page.svelte.ts) reads it.
//
// mockup: the jobs below are made up until the core's job table answers (the design's "The job, a common piece any
// feature uses"); the shapes follow that design.

/** The features that add jobs, as the design's "The features that use it" names them. */
export type FeatureKey = 'memory' | 'reminders' | 'upgrades' | 'knowledge' | 'messages' | 'quiet' | 'missed' | 'limits';

export const FEATURE_NAME: Record<FeatureKey, string> = {
  memory: 'Memory',
  reminders: 'Reminders',
  upgrades: 'App upgrades',
  knowledge: 'Knowledge',
  messages: 'Messages to people',
  quiet: 'Quiet hours',
  missed: 'Missed messages',
  limits: "Hiro's limits"
};

/** Each feature's colour, fixed so no two features share one (the kit's eight category colours). */
export const FEATURE_CAT: Record<FeatureKey, number> = {
  memory: 1,
  reminders: 2,
  upgrades: 3,
  knowledge: 4,
  messages: 5,
  quiet: 6,
  missed: 7,
  limits: 8
};

/** When a feature adds a job: always, or only when the feature needs one. */
export const FEATURE_USE: Record<FeatureKey, 'always' | 'when needed'> = {
  memory: 'always',
  reminders: 'always',
  upgrades: 'always',
  knowledge: 'always',
  messages: 'when needed',
  quiet: 'when needed',
  missed: 'when needed',
  limits: 'when needed'
};

/** Where a job stands now. */
export type JobState = 'waiting' | 'running' | 'done' | 'failed' | 'skipped';

/** The stages of a job's journey, as the flow at the top of the page draws them. */
export type Stage = 'added' | 'waiting' | 'running' | 'done' | 'again' | 'failed' | 'skipped';

export const STAGE_NAME: Record<Stage, string> = {
  added: 'Added',
  waiting: 'Waiting',
  running: 'Running',
  done: 'Done',
  again: 'Tried again',
  failed: 'Failed',
  skipped: 'Skipped'
};

export const STATE_NAME: Record<JobState, string> = {
  waiting: 'Waiting',
  running: 'Running',
  done: 'Done',
  failed: 'Failed',
  skipped: 'Skipped'
};

/** What happens when a job has no tries left, as the feature registered. */
export type Ending = 'kept' | 'skip' | 'never';

export const ENDING_NAME: Record<Ending, string> = {
  kept: 'Kept as failed, for the owner',
  skip: 'Skipped, with a warning',
  never: 'Never given up; the owner is told'
};

export type RunOutcome = 'finished' | 'failed' | 'cut off' | 'later';

/** One run of a job. */
export type Run = { at: number; took: string; outcome: RunOutcome; step?: string; error?: string };

/** One job, as the job table keeps it. */
export type Job = {
  id: string;
  feature: FeatureKey;
  /** The work in plain words. */
  what: string;
  state: JobState;
  /** When the job is due, or ran last when it is over. */
  due: number;
  repeats?: string;
  failures: number;
  allowed: number;
  ending: Ending;
  ownerTold: boolean;
  /** The steps of the work, in order, and the last one finished. */
  steps: string[];
  stepReached?: string;
  lastError?: string;
  runs: Run[];
};

/** The stages a job went through: its path, lit in the flow. */
export function pathOf(job: Job): Set<Stage> {
  const path = new Set<Stage>(['added', 'waiting']);
  if (job.runs.length > 0 || job.state === 'running') path.add('running');
  if (job.runs.some((r) => r.outcome === 'failed' || r.outcome === 'cut off')) path.add('again');
  if (job.state === 'done') path.add('done');
  if (job.state === 'failed') path.add('failed');
  if (job.state === 'skipped') path.add('skipped');
  return path;
}

/** How many jobs are at each stage now, and how many went through a retry or ended. */
export function stageCounts(jobs: Job[]): Record<Stage, number> {
  const counts: Record<Stage, number> = { added: jobs.length, waiting: 0, running: 0, done: 0, again: 0, failed: 0, skipped: 0 };
  for (const j of jobs) {
    counts[j.state] += 1;
    if (pathOf(j).has('again')) counts.again += 1;
  }
  return counts;
}

export type JobFilters = { features: FeatureKey[]; stage: Stage | null; query: string };

/** The jobs the filters keep: the features picked (none: all), the stage picked in the flow, the words searched. */
export function filterJobs(jobs: Job[], f: JobFilters): Job[] {
  const q = f.query.trim().toLowerCase();
  return jobs.filter(
    (j) =>
      (f.features.length === 0 || f.features.includes(j.feature)) &&
      (f.stage === null || f.stage === 'added' || pathOf(j).has(f.stage)) &&
      (!q || j.what.toLowerCase().includes(q) || FEATURE_NAME[j.feature].toLowerCase().includes(q))
  );
}

/** The failures line: "2 of 20", "None", or "No limit". */
export function failuresLine(job: Job): string {
  if (job.failures === 0) return 'None';
  return job.ending === 'never' ? `${job.failures}, no limit` : `${job.failures} of ${job.allowed}`;
}

const MIN = 60_000;
const HOUR = 60 * MIN;

/** mockup: a day of the house's jobs, around `now`. */
export function mockJobs(now: number): Job[] {
  return [
    {
      id: 'upgrade-nethiro',
      feature: 'upgrades',
      what: 'Upgrade NetHiro to 0.4.2',
      state: 'running',
      due: now - 3 * MIN,
      failures: 1,
      allowed: 3,
      ending: 'kept',
      ownerTold: true,
      steps: ['Unpack the release', 'Try the migrations on a copy', 'Switch to the new release', 'Check health'],
      stepReached: 'Try the migrations on a copy',
      lastError: 'The core stopped during this run',
      runs: [{ at: now - 3 * MIN, took: '40 s', outcome: 'cut off', step: 'Try the migrations on a copy', error: 'The core stopped during this run' }]
    },
    {
      id: 'whatsapp-waiting',
      feature: 'messages',
      what: 'Send 2 messages waiting for WhatsApp',
      state: 'waiting',
      due: now + 8 * MIN,
      failures: 3,
      allowed: 20,
      ending: 'kept',
      ownerTold: true,
      steps: ['Hand each waiting message over'],
      lastError: 'WhatsApp is not connected',
      runs: [
        { at: now - 22 * MIN, took: '1 s', outcome: 'failed', error: 'WhatsApp is not connected' },
        { at: now - 20 * MIN, took: '1 s', outcome: 'failed', error: 'WhatsApp is not connected' },
        { at: now - 16 * MIN, took: '1 s', outcome: 'failed', error: 'WhatsApp is not connected' }
      ]
    },
    {
      id: 'quiet-nethiro-down',
      feature: 'quiet',
      what: 'WhatsApp copy to Michel: NetHiro is down',
      state: 'waiting',
      due: now + 6 * HOUR,
      failures: 0,
      allowed: 20,
      ending: 'kept',
      ownerTold: false,
      steps: ['Send the copy when quiet hours end'],
      runs: []
    },
    {
      id: 'import-recipes',
      feature: 'knowledge',
      what: 'Import "Family recipes" (32 files)',
      state: 'failed',
      due: now - 2 * HOUR,
      failures: 5,
      allowed: 5,
      ending: 'kept',
      ownerTold: true,
      steps: ['Read the files', 'Split them', 'Embed them', 'Index them'],
      stepReached: 'Split them',
      lastError: 'The embedding model is not downloaded',
      runs: [
        { at: now - 6 * HOUR, took: '12 s', outcome: 'failed', step: 'Split them', error: 'The embedding model is not downloaded' },
        { at: now - 2 * HOUR, took: '3 s', outcome: 'failed', step: 'Split them', error: 'The embedding model is not downloaded' }
      ]
    },
    {
      id: 'save-michel',
      feature: 'memory',
      what: "Save Michel's chat with Hiro",
      state: 'waiting',
      due: now + 40 * MIN,
      failures: 0,
      allowed: 3,
      ending: 'skip',
      ownerTold: false,
      steps: ['Take the window', 'Find the facts', 'Save to memory'],
      runs: []
    },
    {
      id: 'save-sara',
      feature: 'memory',
      what: "Save Sara's chat with Hiro, window of 3:10 PM",
      state: 'skipped',
      due: now - 50 * MIN,
      failures: 3,
      allowed: 3,
      ending: 'skip',
      ownerTold: false,
      steps: ['Take the window', 'Find the facts', 'Save to memory'],
      stepReached: 'Take the window',
      lastError: 'The AI answered with no facts',
      runs: [
        { at: now - 3 * HOUR, took: '9 s', outcome: 'failed', step: 'Take the window', error: 'The AI answered with no facts' },
        { at: now - 2 * HOUR, took: '8 s', outcome: 'failed', step: 'Take the window', error: 'The AI answered with no facts' },
        { at: now - 50 * MIN, took: '9 s', outcome: 'failed', step: 'Take the window', error: 'The AI answered with no facts' }
      ]
    },
    {
      id: 'save-omar',
      feature: 'memory',
      what: "Save Omar's chat with Hiro",
      state: 'done',
      due: now - 90 * MIN,
      failures: 0,
      allowed: 3,
      ending: 'skip',
      ownerTold: false,
      steps: ['Take the window', 'Find the facts', 'Save to memory'],
      stepReached: 'Save to memory',
      runs: [{ at: now - 90 * MIN, took: '14 s', outcome: 'finished', step: 'Save to memory' }]
    },
    {
      id: 'reminder-dentist',
      feature: 'reminders',
      what: 'Remind Michel: the dentist at 4:00 PM',
      state: 'waiting',
      due: now + 25 * MIN,
      failures: 0,
      allowed: 20,
      ending: 'never',
      ownerTold: true,
      steps: ['Send the reminder'],
      runs: []
    },
    {
      id: 'look-plumber',
      feature: 'reminders',
      what: 'Look again at "Call the plumber"',
      state: 'waiting',
      due: now + 18 * HOUR,
      failures: 0,
      allowed: 20,
      ending: 'never',
      ownerTold: true,
      steps: ['Read the reminder again'],
      runs: []
    },
    {
      id: 'download-reranker',
      feature: 'knowledge',
      what: 'Download the reranking model',
      state: 'done',
      due: now - 4 * HOUR,
      failures: 1,
      allowed: 5,
      ending: 'kept',
      ownerTold: true,
      steps: ['Download', 'Check the files'],
      stepReached: 'Check the files',
      runs: [
        { at: now - 5 * HOUR, took: '2 min', outcome: 'cut off', step: 'Download', error: 'The core stopped during this run' },
        { at: now - 4 * HOUR, took: '1 min', outcome: 'finished', step: 'Check the files' }
      ]
    },
    {
      id: 'missed-sara',
      feature: 'missed',
      what: 'Tell Sara what was missed while Hiro was off',
      state: 'done',
      due: now - 7 * HOUR,
      failures: 0,
      allowed: 20,
      ending: 'kept',
      ownerTold: false,
      steps: ['Send one notice'],
      stepReached: 'Send one notice',
      runs: [{ at: now - 7 * HOUR, took: '1 s', outcome: 'finished', step: 'Send one notice' }]
    },
    {
      id: 'gate-review',
      feature: 'limits',
      what: 'Judge again a check-in held for quiet hours',
      state: 'waiting',
      due: now + 6 * HOUR + 5 * MIN,
      failures: 0,
      allowed: 20,
      ending: 'never',
      ownerTold: true,
      steps: ['Judge the held message again'],
      runs: []
    }
  ];
}
