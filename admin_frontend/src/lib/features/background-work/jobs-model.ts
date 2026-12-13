// The Background work page (Hiro Row 1 - Ground B, phase 10): the jobs of the core's job table, by the feature that
// added them, and the journey every job follows. Pure: the page's controller (background-work-page.svelte.ts) reads it.
import type { JobData, JobEnding, JobState, RunOutcome } from '$lib/api/jobs';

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

export const ENDING_NAME: Record<JobEnding, string> = {
  kept: 'Kept as failed, for the owner',
  skip: 'Skipped, with a warning',
  never: 'Never given up; tried again every hour',
  '': 'Not known while the core is stopped'
};

export const OUTCOME_NAME: Record<RunOutcome, string> = {
  done: 'Finished',
  failed: 'Failed',
  later: 'Put off',
  'cut off': 'Cut off by a stop',
  'gave up': 'Failed for good',
  skipped: 'Skipped',
  'keeps trying': 'Failed, still tried'
};

/** The outcomes that count as a failure: the job went back to waiting, or ended. */
const FAILED_RUN: ReadonlySet<RunOutcome> = new Set(['failed', 'cut off', 'gave up', 'skipped', 'keeps trying']);

/** The stages a job went through: its path, lit in the flow. */
export function pathOf(job: JobData): Set<Stage> {
  const path = new Set<Stage>(['added', 'waiting']);
  if (job.runs.length > 0 || job.state === 'running') path.add('running');
  if (job.runs.some((r) => FAILED_RUN.has(r.outcome))) path.add('again');
  if (job.state === 'done' || job.state === 'failed' || job.state === 'skipped') path.add(job.state);
  return path;
}

/** How many jobs stand at each stage now; Tried again counts the jobs that failed on the way, Added all of them. */
export function stageCounts(jobs: JobData[]): Record<Stage, number> {
  const counts: Record<Stage, number> = { added: jobs.length, waiting: 0, running: 0, done: 0, again: 0, failed: 0, skipped: 0 };
  for (const j of jobs) {
    counts[j.state] += 1;
    if (pathOf(j).has('again')) counts.again += 1;
  }
  return counts;
}

/** The features the jobs come from, by name, so the toggles stay put while jobs come and go. */
export function featuresOf(jobs: JobData[]): string[] {
  return [...new Set(jobs.map((j) => j.feature))].sort((a, b) => a.localeCompare(b));
}

export type JobFilters = { features: string[]; stage: Stage | null; query: string };

/** The jobs the filters keep: the features picked (none: all), the stage picked in the flow, the words searched. */
export function filterJobs(jobs: JobData[], f: JobFilters): JobData[] {
  const q = f.query.trim().toLowerCase();
  return jobs.filter(
    (j) =>
      (f.features.length === 0 || f.features.includes(j.feature)) &&
      (f.stage === null || f.stage === 'added' || pathOf(j).has(f.stage)) &&
      (!q || j.what.toLowerCase().includes(q) || j.feature.toLowerCase().includes(q))
  );
}

/** The failures line: "None", "2 of 20", or "4, no limit" for a job never given up. */
export function failuresLine(job: JobData): string {
  if (job.failures === 0) return 'None';
  if (job.ending === 'never') return `${job.failures}, no limit`;
  return job.allowed > 0 ? `${job.failures} of ${job.allowed}` : String(job.failures);
}

/** When the job is due, or when it ran last once it ended (its newest run). */
export function whenOf(job: JobData): string {
  return job.state === 'waiting' || job.state === 'failed' ? job.due : (job.runs[0]?.at ?? job.due);
}

/** How long a job waited from being added to its first run, in milliseconds; null when either is unknown. */
export function waitedMs(job: JobData): number | null {
  if (!job.added_at || !job.first_run) return null;
  return Math.max(0, Date.parse(job.first_run) - Date.parse(job.added_at));
}

/** A length of time in words: "40 s", "3 min", "2 h 5 min", "3 days". */
export function lengthWords(ms: number): string {
  const s = Math.round(ms / 1000);
  if (s < 60) return `${s} s`;
  const min = Math.round(s / 60);
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60);
  if (h < 48) return min % 60 ? `${h} h ${min % 60} min` : `${h} h`;
  return `${Math.round(h / 24)} days`;
}
