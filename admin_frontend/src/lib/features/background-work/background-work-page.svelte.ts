// The Background work page: the job table's jobs, the features picked, the stage picked in the flow, the words
// searched, the job open in the side panel and the one the pointer is on in the list.
//
// mockup: the jobs are made up (jobs-model.ts, mockJobs) until the core's job table answers.
import { filterJobs, mockJobs, pathOf, stageCounts, type FeatureKey, type Job, type JobFilters, type Stage } from './jobs-model';

export class BackgroundWorkPage {
  readonly now = Date.now();
  readonly all: Job[] = mockJobs(this.now); // mockup
  readonly counts = stageCounts(this.all);

  filters = $state<JobFilters>({ features: [], stage: null, query: '' });
  readonly jobs = $derived(filterJobs(this.all, this.filters));

  openId = $state<string | null>(null);
  readonly open = $derived(this.openId === null ? null : (this.all.find((j) => j.id === this.openId) ?? null));

  hoveredId = $state<string | null>(null);
  /** The path lit in the flow at the top: the job the pointer is on in the list. */
  readonly lit = $derived.by(() => {
    const j = this.hoveredId === null ? null : this.all.find((x) => x.id === this.hoveredId);
    return j ? pathOf(j) : null;
  });

  /** A stage picked in the flow shows the jobs that went through it; a second click shows all again. */
  pickStage = (stage: Stage) => {
    this.filters.stage = this.filters.stage === stage || stage === 'added' ? null : stage;
  };

  setFeatures = (features: string[]) => {
    this.filters.features = features as FeatureKey[];
  };

  show = (job: Job) => {
    this.openId = job.id;
  };

  hover = (job: Job | null) => {
    this.hoveredId = job?.id ?? null;
  };
}
