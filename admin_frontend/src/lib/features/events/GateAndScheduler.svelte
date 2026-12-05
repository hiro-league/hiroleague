<script lang="ts">
  // mockup: two of the Events page's tabs, each one table. "Held at the gate": the gate's waiting list, each held
  // event with the rule that held it, until when, and when the gate judges again. "Wake-ups": the scheduler's list,
  // what ran that day and what waits, who set each, and what it set off.
  //
  // Built from: the UI kit's TableShell and EmptyState; shadcn-svelte's Table and Badge.
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import TableShell from '$kit/ui/table-shell.svelte';
  import EmptyState from '$kit/ui/empty-state.svelte';
  import { dateTime } from '$kit/format/time';
  import { KIND_LABEL, type HubEvent, type Wakeup } from './events-model';

  interface Props {
    show: 'held' | 'wakeups';
    held: HubEvent[];
    wakeups: Wakeup[];
    now: number;
    onopen: (e: HubEvent) => void;
  }
  let { show, held, wakeups, now, onopen }: Props = $props();
</script>

{#if show === 'held'}
  {#if held.length}
    <TableShell>
      <Table.Root>
        <Table.Header>
          <Table.Row>
            <Table.Head class="w-48">Arrived</Table.Head>
            <Table.Head class="w-40">Kind</Table.Head>
            <Table.Head>What it carries</Table.Head>
            <Table.Head class="w-48">Held by</Table.Head>
            <Table.Head class="w-48">Judged again</Table.Head>
          </Table.Row>
        </Table.Header>
        <Table.Body>
          {#each held as e (e.id)}
            {@const last = e.judgements[e.judgements.length - 1]}
            <Table.Row class="cursor-pointer" onclick={() => onopen(e)}>
              <Table.Cell class="tabular-nums text-muted-foreground">{dateTime(e.at, { now })}</Table.Cell>
              <Table.Cell>{KIND_LABEL[e.kind]}</Table.Cell>
              <Table.Cell class="whitespace-normal font-medium">{e.about}</Table.Cell>
              <Table.Cell>{e.rule}</Table.Cell>
              <Table.Cell class="tabular-nums">{last.until ? dateTime(last.until, { now }) : '—'}</Table.Cell>
            </Table.Row>
          {/each}
        </Table.Body>
      </Table.Root>
    </TableShell>
  {:else}
    <EmptyState message="Nothing is held at the gate" />
  {/if}
{:else}
  <TableShell>
    <Table.Root>
      <Table.Header>
        <Table.Row>
          <Table.Head class="w-48">Time</Table.Head>
          <Table.Head>For</Table.Head>
          <Table.Head class="w-36">Repeats</Table.Head>
          <Table.Head class="w-40">Set by</Table.Head>
          <Table.Head class="w-28">State</Table.Head>
          <Table.Head>Set off</Table.Head>
        </Table.Row>
      </Table.Header>
      <Table.Body>
        {#each wakeups as w (w.id)}
          <Table.Row>
            <Table.Cell class="tabular-nums text-muted-foreground">{dateTime(w.at, { now })}</Table.Cell>
            <Table.Cell class="whitespace-normal font-medium">{w.what}</Table.Cell>
            <Table.Cell>{w.repeats || 'Once'}</Table.Cell>
            <Table.Cell>{w.setBy}</Table.Cell>
            <Table.Cell><Badge variant={w.state === 'ran' ? 'secondary' : 'outline'}>{w.state === 'ran' ? 'Ran' : 'Waiting'}</Badge></Table.Cell>
            <Table.Cell class="text-muted-foreground">{w.result ?? '—'}</Table.Cell>
          </Table.Row>
        {/each}
      </Table.Body>
    </Table.Root>
  </TableShell>
{/if}
