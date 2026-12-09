<script lang="ts">
  // The jobs, one row each: the work in plain words, the feature that added it, where it stands, its failures, when
  // it is due (or ran last, once it ended) and its last error. The pointer on a row lights the job's path in the flow
  // above; a click opens the job in the side panel.
  //
  // Built from: the UI kit's TableShell and StatusDot; shadcn-svelte's Table; the kit's category colours.
  import * as Table from '$kit/components/ui/table/index.js';
  import TableShell from '$kit/ui/table-shell.svelte';
  import StatusDot from '$kit/ui/status-dot.svelte';
  import { CAT, categoryOf } from '$kit/ui/category';
  import { dateTime } from '$kit/format/time';
  import { cn } from '$lib/utils';
  import type { JobData, JobState } from '$lib/api/jobs';
  import { STATE_NAME, failuresLine, whenOf } from './jobs-model';

  interface Props {
    jobs: JobData[];
    now: number;
    onopen: (job: JobData) => void;
    onhover: (job: JobData | null) => void;
  }
  let { jobs, now, onopen, onhover }: Props = $props();

  const TONE: Record<JobState, 'ok' | 'warn' | 'error' | 'info' | 'off'> = {
    waiting: 'info',
    running: 'warn',
    done: 'ok',
    failed: 'error',
    skipped: 'off'
  };
</script>

<TableShell>
  <Table.Root>
    <Table.Header>
      <Table.Row>
        <Table.Head>Job</Table.Head>
        <Table.Head>Feature</Table.Head>
        <Table.Head>Where it stands</Table.Head>
        <Table.Head>Failures</Table.Head>
        <Table.Head>Due or last run</Table.Head>
        <Table.Head>Last error</Table.Head>
      </Table.Row>
    </Table.Header>
    <Table.Body>
      {#each jobs as job (job.id)}
        <Table.Row
          class="cursor-pointer"
          onclick={() => onopen(job)}
          onmouseenter={() => onhover(job)}
          onmouseleave={() => onhover(null)}
        >
          <Table.Cell class="font-medium">{job.what}</Table.Cell>
          <Table.Cell>
            <span class={cn('rounded-md border px-1.5 py-0.5 text-xs', CAT.chip[categoryOf(job.feature)])}>{job.feature}</span>
          </Table.Cell>
          <Table.Cell>
            <span class="inline-flex items-center gap-2">
              <StatusDot tone={TONE[job.state]} pulse={job.state === 'running'} />{STATE_NAME[job.state]}
            </span>
          </Table.Cell>
          <Table.Cell class="tabular-nums text-muted-foreground">{failuresLine(job)}</Table.Cell>
          <Table.Cell class="tabular-nums">{dateTime(whenOf(job), { now })}</Table.Cell>
          <Table.Cell class="max-w-64 truncate text-muted-foreground" title={job.last_error}>{job.last_error}</Table.Cell>
        </Table.Row>
      {/each}
    </Table.Body>
  </Table.Root>
</TableShell>
