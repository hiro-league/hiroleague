<script lang="ts">
  // Two of the Events page's tabs, each one table. "Held at the gate": the gate's waiting list now, each held event
  // with the rule that holds it and when the gate judges it again (a click opens its journey). "Wake-ups": the
  // scheduler's list, what ran that day and (today) what waits, who set each, and what it set off.
  //
  // Built from: the UI kit's TableShell and EmptyState; shadcn-svelte's Table and Badge.
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import TableShell from '$kit/ui/table-shell.svelte';
  import EmptyState from '$kit/ui/empty-state.svelte';
  import { dateTime } from '$kit/format/time';
  import type { HeldEvent, HubEvent, Wakeup } from './events-model';

  interface Props {
    show: 'held' | 'wakeups';
    held: HeldEvent[];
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
            <Table.Row class="cursor-pointer" onclick={() => onopen(e)}>
              <Table.Cell class="tabular-nums text-muted-foreground">{e.at ? dateTime(e.at, { now }) : '—'}</Table.Cell>
              <Table.Cell>{e.kindLabel}</Table.Cell>
              <Table.Cell class="whitespace-normal font-medium">{e.about}</Table.Cell>
              <Table.Cell class="whitespace-normal">{e.heldBy}</Table.Cell>
              <Table.Cell class="tabular-nums">{e.reviewAt ? dateTime(e.reviewAt, { now }) : '—'}</Table.Cell>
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
            <Table.Cell class="whitespace-normal text-muted-foreground">{w.result || '—'}</Table.Cell>
          </Table.Row>
        {/each}
      </Table.Body>
    </Table.Root>
  </TableShell>
{/if}
