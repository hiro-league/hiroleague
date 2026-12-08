<script lang="ts">
  // One job in the side panel: its facts, its path through the journey, its steps (the last one finished marked),
  // and its runs, newest first. Run again and Clear are the owner's.
  //
  // mockup: Run again and Clear do nothing yet.
  //
  // Built from: the admin's DetailFieldGrid; the UI kit's SectionLabel and StatusDot; shadcn-svelte's Button; this
  // folder's flow.
  import { Check } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import StatusDot from '$kit/ui/status-dot.svelte';
  import DetailFieldGrid from '$lib/components/page/DetailFieldGrid.svelte';
  import { dateTime } from '$kit/format/time';
  import { cn } from '$lib/utils';
  import JobFlow from './JobFlow.svelte';
  import { ENDING_NAME, FEATURE_NAME, FEATURE_USE, failuresLine, pathOf, type Job, type RunOutcome } from './jobs-model';

  interface Props {
    job: Job;
    now: number;
  }
  let { job, now }: Props = $props();

  const OUTCOME: Record<RunOutcome, { tone: 'ok' | 'warn' | 'error' | 'off'; label: string }> = {
    finished: { tone: 'ok', label: 'Finished' },
    failed: { tone: 'error', label: 'Failed' },
    'cut off': { tone: 'warn', label: 'Cut off by a stop' },
    later: { tone: 'off', label: 'Put off' }
  };

  const reached = $derived(job.stepReached ? job.steps.indexOf(job.stepReached) : -1);
  const rows = $derived([
    [
      { label: 'Feature', value: `${FEATURE_NAME[job.feature]} (${FEATURE_USE[job.feature]})` },
      { label: job.state === 'waiting' || job.state === 'running' ? 'Due' : 'Last run', value: dateTime(job.due, { now }) }
    ],
    [
      { label: 'Repeats', value: job.repeats ?? 'No' },
      { label: 'Failures', value: failuresLine(job) }
    ],
    [
      { label: 'Failures allowed', value: job.ending === 'never' ? 'No limit' : String(job.allowed) },
      { label: 'Owner told', value: job.ownerTold ? 'Yes' : 'No' }
    ],
    { label: 'When no tries are left', value: ENDING_NAME[job.ending], wrap: true },
    ...(job.lastError ? [{ label: 'Last error', value: job.lastError, wrap: true }] : [])
  ]);
</script>

<div class="grid gap-5">
  <JobFlow lit={pathOf(job)} small />

  <DetailFieldGrid {rows} />

  <div class="grid gap-2">
    <SectionLabel level={3}>Steps</SectionLabel>
    <ol class="grid gap-1 text-sm">
      {#each job.steps as step, i (step)}
        <li class={cn('flex items-center gap-2', i > reached && 'text-muted-foreground')}>
          {#if i <= reached}
            <Check class="size-4 text-success" aria-label="Finished" />
          {:else}
            <span class="grid size-4 place-items-center text-xs tabular-nums">{i + 1}</span>
          {/if}
          {step}
        </li>
      {/each}
    </ol>
  </div>

  <div class="grid gap-2">
    <SectionLabel level={3}>Runs</SectionLabel>
    {#if job.runs.length === 0}
      <p class="text-sm text-muted-foreground">Not run yet</p>
    {:else}
      <ul class="grid gap-2 text-sm">
        {#each [...job.runs].reverse() as run (run.at)}
          <li class="grid gap-0.5 rounded-md border px-3 py-2">
            <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span class="inline-flex items-center gap-2 font-medium">
                <StatusDot tone={OUTCOME[run.outcome].tone} />{OUTCOME[run.outcome].label}
              </span>
              <span class="tabular-nums text-muted-foreground">{dateTime(run.at, { now })}</span>
              <span class="tabular-nums text-muted-foreground">took {run.took}</span>
            </div>
            {#if run.step}<span class="text-xs text-muted-foreground">Last step: {run.step}</span>{/if}
            {#if run.error}<span class="text-xs text-destructive">{run.error}</span>{/if}
          </li>
        {/each}
      </ul>
    {/if}
  </div>

  <div class="flex gap-2">
    <Button variant="outline" size="sm" disabled={job.state === 'running'}>Run again</Button>
    <Button variant="outline" size="sm" disabled={job.state === 'running'}>Clear</Button>
  </div>
</div>
