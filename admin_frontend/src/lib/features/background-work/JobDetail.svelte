<script lang="ts">
  // One job in the side panel: its path through the journey; its times (added, first and last run, how long it waited,
  // its tries); every setting of its feature and of the job; the feature's own details of it, with a link to the
  // feature's page; its runs, newest first. Run again where its feature allows it, Clear on a job that failed for
  // good: the owner's (the core refuses anyone else).
  //
  // Built from: the admin's DetailFieldGrid; the UI kit's SectionLabel and StatusDot; shadcn-svelte's Button; this
  // folder's flow.
  import { resolve } from '$app/paths';
  import { Button } from '$kit/components/ui/button/index.js';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import StatusDot from '$kit/ui/status-dot.svelte';
  import DetailFieldGrid from '$lib/components/page/DetailFieldGrid.svelte';
  import { dateTime } from '$kit/format/time';
  import { cn } from '$lib/utils';
  import type { JobData, RunOutcome } from '$lib/api/jobs';
  import JobFlow from './JobFlow.svelte';
  import { ENDING_NAME, OUTCOME_NAME, failuresLine, lengthWords, pathOf, waitedMs } from './jobs-model';

  interface Props {
    job: JobData;
    now: number;
    /** The line under the buttons: what Run again or Clear did, or why it was refused. */
    result: { text: string; error: boolean } | null;
    busy: boolean;
    onrunagain: (job: JobData) => void;
    onclear: (job: JobData) => void;
  }
  let { job, now, result, busy, onrunagain, onclear }: Props = $props();

  const TONE: Record<RunOutcome, 'ok' | 'warn' | 'error' | 'off'> = {
    done: 'ok',
    failed: 'error',
    later: 'off',
    'cut off': 'warn',
    'gave up': 'error',
    skipped: 'off',
    'keeps trying': 'error'
  };

  const when = (iso: string) => (iso ? dateTime(iso, { now }) : '—');
  const waited = $derived(waitedMs(job));
  const ended = $derived(job.state === 'done' || job.state === 'skipped');

  const times = $derived([
    [
      { label: 'Added', value: when(job.added_at) },
      { label: ended ? 'Ended' : job.state === 'running' ? 'Running since' : 'Due', value: when(ended ? (job.runs[0]?.at ?? '') : job.state === 'running' ? job.running_since : job.due) }
    ],
    [
      { label: 'First run', value: when(job.first_run) },
      { label: 'Waited before its first run', value: waited === null ? '—' : lengthWords(waited) }
    ],
    [
      { label: 'Tries', value: job.tries ? `${job.tries}, ${job.failed_runs} failed` : 'Not run yet' },
      { label: 'Failures in a row', value: failuresLine(job) }
    ]
  ]);

  const settings = $derived([
    [
      { label: 'Feature', value: job.feature },
      { label: 'Repeats', value: job.repeats }
    ],
    [
      { label: 'Failures allowed', value: job.ending === 'never' ? 'No limit' : job.allowed ? String(job.allowed) : '—' },
      { label: 'Owner told when it gives up', value: job.owner_told ? 'Yes' : 'No' }
    ],
    { label: 'When no tries are left', value: ENDING_NAME[job.ending], wrap: true },
    { label: 'The owner may run it again', value: job.run_again_allowed ? 'Yes' : 'No: running its work twice may not be safe', wrap: true },
    ...(job.step ? [{ label: 'Last step finished', value: job.step, wrap: true }] : []),
    ...(job.last_error ? [{ label: 'Last error', value: job.last_error, wrap: true }] : [])
  ]);
</script>

<div class="grid gap-5">
  <JobFlow lit={pathOf(job)} small />

  <div class="grid gap-2">
    <SectionLabel level={3}>Times</SectionLabel>
    <DetailFieldGrid rows={times} />
  </div>

  <div class="grid gap-2">
    <SectionLabel level={3}>Settings</SectionLabel>
    <DetailFieldGrid rows={settings} />
  </div>

  {#if job.details.length || job.link}
    <div class="grid gap-2">
      <SectionLabel level={3}>
        Details
        {#snippet actions()}
          {#if job.link}<a class="text-xs text-primary hover:underline" href={resolve(job.link as '/')}>Open in {job.feature}</a>{/if}
        {/snippet}
      </SectionLabel>
      {#if job.details.length}<DetailFieldGrid rows={job.details.map((d) => ({ ...d, wrap: true }))} />{/if}
    </div>
  {/if}

  <div class="grid gap-2">
    <SectionLabel level={3}>Runs</SectionLabel>
    {#if job.runs.length === 0}
      <p class="text-sm text-muted-foreground">Not run yet</p>
    {:else}
      <ul class="grid gap-2 text-sm">
        {#each job.runs as run (run.at + run.outcome)}
          <li class="grid gap-0.5 rounded-md border px-3 py-2">
            <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span class="inline-flex items-center gap-2 font-medium">
                <StatusDot tone={TONE[run.outcome]} />{OUTCOME_NAME[run.outcome]}
              </span>
              <span class="tabular-nums text-muted-foreground">{when(run.at)}</span>
              <span class="tabular-nums text-muted-foreground">took {lengthWords(run.took_ms)}</span>
            </div>
            {#if run.step}<span class="text-xs text-muted-foreground">Last step: {run.step}</span>{/if}
            {#if run.error}<span class="text-xs text-destructive">{run.error}</span>{/if}
            {#if run.words}<span class="text-xs text-muted-foreground">{run.words}</span>{/if}
            {#if run.set_off}<span class="text-xs text-muted-foreground">Set off: {run.set_off}</span>{/if}
          </li>
        {/each}
      </ul>
    {/if}
  </div>

  {#if job.may_run_again || job.may_clear}
    <div class="grid gap-1.5">
      <div class="flex gap-2">
        {#if job.may_run_again}<Button variant="outline" size="sm" disabled={busy} onclick={() => onrunagain(job)}>Run again</Button>{/if}
        {#if job.may_clear}<Button variant="outline" size="sm" disabled={busy} onclick={() => onclear(job)}>Clear</Button>{/if}
      </div>
      {#if result}<p class={cn('text-sm', result.error ? 'text-destructive' : 'text-success')}>{result.text}</p>{/if}
    </div>
  {/if}
</div>
