import { describe, expect, it } from 'vitest';
import type { JobData, JobRunData } from '$lib/api/jobs';
import { failuresLine, featuresOf, filterJobs, lengthWords, pathOf, stageCounts, waitedMs, whenOf } from './jobs-model';

const run = (at: string, outcome: JobRunData['outcome']): JobRunData => ({
  at, due_at: at, took_ms: 1000, outcome, step: '', error: '', words: '', story_id: '', set_off: ''
});

/** One job as the core answers it, with what a test changes. */
function job(id: string, over: Partial<JobData> = {}): JobData {
  return {
    id, part: 'memory', purpose: id, feature: 'Memory', what: `Save ${id}`, state: 'waiting',
    due: '2026-12-08T12:00:00Z', repeats: 'Once', added_at: '', first_run: '', tries: 0, failed_runs: 0,
    failures: 0, allowed: 3, ending: 'skip', owner_told: false, run_again_allowed: false, may_run_again: false,
    may_clear: false, step: '', last_error: '', running_since: '', details: [], link: '', runs: [], ...over
  };
}

const jobs = [
  job('waiting'),
  job('cut', { state: 'done', runs: [run('2026-12-08T11:00:00Z', 'done'), run('2026-12-08T10:00:00Z', 'cut off')] }),
  job('failed', { feature: 'App upgrades', state: 'failed', failures: 3, ending: 'kept', runs: [run('2026-12-08T09:00:00Z', 'gave up')] }),
  job('skipped', { state: 'skipped', runs: [run('2026-12-08T08:00:00Z', 'skipped')] }),
  job('plumber', { feature: 'Reminders', what: 'Look again at "Call the plumber"', ending: 'never', failures: 4 })
];

describe('pathOf', () => {
  it('lights only added and waiting for a job not run yet', () => {
    expect([...pathOf(jobs[0])].sort()).toEqual(['added', 'waiting']);
  });

  it('lights the retry for a job a failure or a stop sent back to waiting', () => {
    expect([...pathOf(jobs[1])].sort()).toEqual(['added', 'again', 'done', 'running', 'waiting']);
  });

  it('lights the ending a job reached', () => {
    expect(pathOf(jobs[2]).has('failed')).toBe(true);
    expect(pathOf(jobs[3]).has('skipped')).toBe(true);
  });
});

describe('stageCounts', () => {
  it('counts every job as added, and each at the stage it stands at now', () => {
    const c = stageCounts(jobs);
    expect(c.added).toBe(jobs.length);
    expect([c.waiting, c.done, c.failed, c.skipped, c.again]).toEqual([2, 1, 1, 1, 3]);
  });
});

describe('filterJobs', () => {
  it('keeps the features picked, or all when none is', () => {
    expect(filterJobs(jobs, { features: [], stage: null, query: '' })).toHaveLength(jobs.length);
    expect(filterJobs(jobs, { features: ['App upgrades'], stage: null, query: '' }).map((j) => j.id)).toEqual(['failed']);
    expect(featuresOf(jobs)).toEqual(['App upgrades', 'Memory', 'Reminders']);
  });

  it('keeps the jobs that went through the stage picked', () => {
    expect(filterJobs(jobs, { features: [], stage: 'again', query: '' }).map((j) => j.id)).toEqual(['cut', 'failed', 'skipped']);
  });

  it('searches the work and the feature, ignoring case', () => {
    expect(filterJobs(jobs, { features: [], stage: null, query: 'PLUMBER' }).map((j) => j.id)).toEqual(['plumber']);
    expect(filterJobs(jobs, { features: [], stage: null, query: 'app upgrades' }).map((j) => j.id)).toEqual(['failed']);
  });
});

describe('the lines a job shows', () => {
  it('says none, a count of the failures allowed, or no limit', () => {
    expect(failuresLine(jobs[0])).toBe('None');
    expect(failuresLine(jobs[2])).toBe('3 of 3');
    expect(failuresLine(jobs[4])).toBe('4, no limit');
  });

  it('shows when a job is due, or when it ran last once it ended', () => {
    expect(whenOf(jobs[0])).toBe('2026-12-08T12:00:00Z');
    expect(whenOf(jobs[1])).toBe('2026-12-08T11:00:00Z');
  });

  it('says how long a job waited before its first run', () => {
    expect(waitedMs(job('w', { added_at: '2026-12-08T10:00:00Z', first_run: '2026-12-08T10:05:00Z' }))).toBe(300_000);
    expect(waitedMs(jobs[0])).toBeNull();
    expect([lengthWords(40_000), lengthWords(180_000), lengthWords(7_500_000), lengthWords(3 * 86_400_000)]).toEqual([
      '40 s', '3 min', '2 h 5 min', '3 days'
    ]);
  });
});
