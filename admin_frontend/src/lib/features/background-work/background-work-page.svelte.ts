// The Background work page: the core's jobs (lib/api/jobs.ts), read again every few seconds so a job is seen moving;
// the features picked, the stage picked in the flow, the words searched, the job open in the side panel, the one the
// pointer is on in the list, and the owner's Run again and Clear.
import { Resource } from '$kit/state/resource.svelte';
import { KeyedAction } from '$kit/state/keyed-action.svelte';
import { ask } from '$kit/ui/confirm.svelte';
import { clearJob, getJobs, runJobAgain, type JobData } from '$lib/api/jobs';
import { featuresOf, filterJobs, pathOf, stageCounts, type JobFilters, type Stage } from './jobs-model';

/** How often the jobs are read again: nothing tells the page when a job moves. */
const EVERY = 5_000;

export class BackgroundWorkPage {
  readonly data = new Resource((signal) => getJobs(signal), { every: EVERY });
  readonly all = $derived(this.data.data?.jobs ?? []);
  /** The live work running now, which a stop waits for (phase 12). */
  readonly running = $derived(this.data.data?.running_now ?? []);
  readonly counts = $derived(stageCounts(this.all));
  readonly features = $derived(featuresOf(this.all));
  /** The moment the list was last read, for the times it shows ("Today, 3:10 PM"). */
  readonly now = $derived.by(() => {
    void this.data.data;
    return Date.now();
  });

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

  /** Run again and Clear, one line each under the side panel's buttons; the list is read again after each. */
  readonly acting = new KeyedAction({ then: () => this.data.reload() });

  /** A stage picked in the flow shows the jobs that went through it; a second click shows all again. */
  pickStage = (stage: Stage) => {
    this.filters.stage = this.filters.stage === stage || stage === 'added' ? null : stage;
  };

  setFeatures = (features: string[]) => {
    this.filters.features = features;
  };

  show = (job: JobData) => {
    this.openId = job.id;
  };

  hover = (job: JobData | null) => {
    this.hoveredId = job?.id ?? null;
  };

  runAgain = (job: JobData) =>
    this.acting.run(job.id, async () => {
      await runJobAgain(job.part, job.purpose);
      return 'Due now: it runs in a moment.';
    });

  clear = async (job: JobData) => {
    const yes = await ask({
      title: 'Clear this job?',
      description: `"${job.what}" leaves the list and its work isn't done. Its runs stay.`,
      action: 'Clear',
      danger: true
    });
    if (!yes) return;
    await this.acting.run(job.id, async () => {
      await clearJob(job.part, job.purpose);
      this.openId = null;
      return 'Cleared.';
    });
  };
}
