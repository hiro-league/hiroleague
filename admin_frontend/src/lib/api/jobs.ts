// The Background work page (Ground B phase 10): every job of the core's job table and the jobs that ended lately, and
// the owner's Run again and Clear. Answered by the core (admin_svelte/routes/jobs.py); the shapes follow its *Out models.
import { api } from '$kit/api/client';

/** Where a job stands now. */
export type JobState = 'waiting' | 'running' | 'failed' | 'done' | 'skipped';

/** How a run ended. */
export type RunOutcome = 'done' | 'failed' | 'later' | 'cut off' | 'gave up' | 'skipped' | 'keeps trying';

/** What happens when a job has no tries left, as its feature registered ('' when the core isn't running). */
export type JobEnding = 'kept' | 'skip' | 'never' | '';

export type JobLineData = { label: string; value: string };

/** One run of a job: when it ran and was due, how long it took, how it ended, the step it reached, its error. */
export type JobRunData = {
  at: string;
  due_at: string;
  took_ms: number;
  outcome: RunOutcome;
  step: string;
  error: string;
  words: string;
  story_id: string;
  /** What the run set off: the events it sent, the held events it judged again, its look round. */
  set_off: string;
};

/** One job, with its times, its feature's terms, its details and its runs (newest first). */
export type JobData = {
  id: string;
  part: string;
  purpose: string;
  feature: string;
  what: string;
  state: JobState;
  due: string;
  repeats: string;
  added_at: string;
  first_run: string;
  tries: number;
  failed_runs: number;
  failures: number;
  allowed: number;
  ending: JobEnding;
  owner_told: boolean;
  /** The feature's term: running a job's work twice is safe. */
  run_again_allowed: boolean;
  /** The owner's button now: allowed, and the job waits or failed. */
  may_run_again: boolean;
  may_clear: boolean;
  step: string;
  last_error: string;
  running_since: string;
  details: JobLineData[];
  link: string;
  runs: JobRunData[];
};

/** One piece of live work running now (Ground B phase 12): who (an app's name, or "core"), its kind, what it is, its
 *  name, since when. A stop waits for it, or cuts it. */
export type RunningData = {
  id: string;
  who: string;
  kind: string;
  what: string;
  name: string | null;
  since: string;
  limit_s: number | null;
  story: string | null;
};

export type JobsData = { jobs: JobData[]; running_now: RunningData[] };
export type RunningNowData = { running_now: RunningData[] };

export type JobActionData = { part: string; purpose: string; done: string };

export const getJobs = (signal?: AbortSignal) => api<JobsData>('jobs', { signal });
/** What a workspace's core runs now, which its restart would wait for. */
export const getRunningNow = (workspaceId: string, signal?: AbortSignal) =>
  api<RunningNowData>(`workspaces/${encodeURIComponent(workspaceId)}/running`, { signal });
export const runJobAgain = (part: string, purpose: string) =>
  api<JobActionData>('jobs/run-again', { method: 'POST', body: { part, purpose } });
export const clearJob = (part: string, purpose: string) =>
  api<JobActionData>('jobs/clear', { method: 'POST', body: { part, purpose } });
