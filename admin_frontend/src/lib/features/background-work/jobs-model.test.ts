import { describe, expect, it } from 'vitest';
import { failuresLine, filterJobs, mockJobs, pathOf, stageCounts, type Job } from './jobs-model';

const NOW = Date.UTC(2026, 11, 8, 12);
const jobs = mockJobs(NOW);
const byId = (id: string): Job => jobs.find((j) => j.id === id)!;

describe('pathOf', () => {
  it('lights only added and waiting for a job not run yet', () => {
    expect([...pathOf(byId('save-michel'))].sort()).toEqual(['added', 'waiting']);
  });

  it('lights the retry for a job that failed or was cut off on the way', () => {
    expect([...pathOf(byId('download-reranker'))].sort()).toEqual(['added', 'again', 'done', 'running', 'waiting']);
  });

  it('lights the ending a job reached', () => {
    expect(pathOf(byId('import-recipes')).has('failed')).toBe(true);
    expect(pathOf(byId('save-sara')).has('skipped')).toBe(true);
  });
});

describe('stageCounts', () => {
  it('counts every job as added, and each at the stage it stands at now', () => {
    const c = stageCounts(jobs);
    expect(c.added).toBe(jobs.length);
    expect(c.waiting + c.running + c.done + c.failed + c.skipped).toBe(jobs.length);
  });
});

describe('filterJobs', () => {
  it('keeps the features picked, or all when none is', () => {
    expect(filterJobs(jobs, { features: [], stage: null, query: '' })).toHaveLength(jobs.length);
    expect(filterJobs(jobs, { features: ['memory'], stage: null, query: '' }).every((j) => j.feature === 'memory')).toBe(true);
  });

  it('keeps the jobs that went through the stage picked', () => {
    const again = filterJobs(jobs, { features: [], stage: 'again', query: '' });
    expect(again.map((j) => j.id)).toContain('download-reranker');
    expect(again.map((j) => j.id)).not.toContain('save-omar');
  });

  it('searches the work and the feature, ignoring case', () => {
    expect(filterJobs(jobs, { features: [], stage: null, query: 'PLUMBER' }).map((j) => j.id)).toEqual(['look-plumber']);
    expect(filterJobs(jobs, { features: [], stage: null, query: 'missed messages' }).map((j) => j.id)).toEqual(['missed-sara']);
  });
});

describe('failuresLine', () => {
  it('says none, a count of the failures allowed, or no limit', () => {
    expect(failuresLine(byId('save-omar'))).toBe('None');
    expect(failuresLine(byId('whatsapp-waiting'))).toBe('3 of 20');
    expect(failuresLine({ ...byId('reminder-dentist'), failures: 4 })).toBe('4, no limit');
  });
});
