<script lang="ts">
  // The day's events (or one day's of a span), newest first: when, its kind, what it carries, who chose the moment, what the gate did
  // (and the rule that held or dropped it), where it went, and how it ended. A click opens its journey.
  //
  // Built from: the UI kit's TableShell and EmptyState; shadcn-svelte's Table and Badge.
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import TableShell from '$kit/ui/table-shell.svelte';
  import EmptyState from '$kit/ui/empty-state.svelte';
  import { clock } from '$kit/format/time';
  import { CHOSEN_LABEL, PART_NAME, VERDICT_LABEL, listRule, type HubEvent } from './events-model';

  interface Props {
    events: HubEvent[];
    onopen: (e: HubEvent) => void;
  }
  let { events, onopen }: Props = $props();

  const VERDICT_VARIANT = { passed: 'secondary', held: 'warning', dropped: 'outline' } as const;
</script>

{#if events.length}
  <TableShell>
    <!-- Fixed columns: over several days each day is a table of its own, and their columns line up -->
    <Table.Root class="table-fixed">
      <Table.Header>
        <Table.Row>
          <Table.Head class="w-24">Time</Table.Head>
          <Table.Head class="w-40">Kind</Table.Head>
          <Table.Head>What it carries</Table.Head>
          <Table.Head class="w-32">Moment chosen by</Table.Head>
          <Table.Head class="w-56">Gate</Table.Head>
          <Table.Head class="w-40">Went to</Table.Head>
          <Table.Head>Outcome</Table.Head>
        </Table.Row>
      </Table.Header>
      <Table.Body>
        {#each events as e (e.id)}
          <Table.Row class="cursor-pointer" onclick={() => onopen(e)}>
            <Table.Cell class="tabular-nums text-muted-foreground">{clock(e.at)}</Table.Cell>
            <Table.Cell>{e.kindLabel}</Table.Cell>
            <Table.Cell class="whitespace-normal font-medium">{e.about}</Table.Cell>
            <Table.Cell>{CHOSEN_LABEL[e.chosenBy]}</Table.Cell>
            <Table.Cell class="whitespace-normal">
              <span class="flex flex-wrap items-center gap-1.5">
                <Badge variant={VERDICT_VARIANT[e.verdict]}>{VERDICT_LABEL[e.verdict]}</Badge>
                {#if listRule(e)}<span class="text-xs text-muted-foreground">{listRule(e)}</span>{/if}
              </span>
            </Table.Cell>
            <Table.Cell>{e.route ? PART_NAME[e.route] : '—'}</Table.Cell>
            <Table.Cell class="whitespace-normal text-muted-foreground">{e.outcome}</Table.Cell>
          </Table.Row>
        {/each}
      </Table.Body>
    </Table.Root>
  </TableShell>
{:else}
  <EmptyState message="No events match these filters" />
{/if}
