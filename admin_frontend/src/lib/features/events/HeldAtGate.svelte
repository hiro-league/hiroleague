<script lang="ts">
  // The Events page's "Held at the gate" tab: the gate's waiting list now, each held event with the rule that holds
  // it and when the gate judges it again (a click opens its journey). (The scheduler's jobs are on Background work.)
  //
  // Built from: the UI kit's TableShell and EmptyState; shadcn-svelte's Table.
  import * as Table from '$kit/components/ui/table/index.js';
  import TableShell from '$kit/ui/table-shell.svelte';
  import EmptyState from '$kit/ui/empty-state.svelte';
  import { dateTime } from '$kit/format/time';
  import type { HeldEvent, HubEvent } from './events-model';

  interface Props {
    held: HeldEvent[];
    now: number;
    onopen: (e: HubEvent) => void;
  }
  let { held, now, onopen }: Props = $props();
</script>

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
