<script lang="ts">
  // The initiation system's two tabs on the Conversation journeys page (Hiro Row 1 - Mind B), beside "Reminder
  // looks": "Initiation wakes", a row per wake of the time trigger (when, for whom, how it ended, its message, the
  // owner's note), and "Memory extraction", a row per run. Both follow the page's days (grouped by day over more than one)
  // and its person filter. A row opens in the side panel with its blocks, where the owner leaves a note.
  //
  // Built from: the UI kit's TableShell, ResourceView and DetailSheet; shadcn-svelte's Table and Badge; this
  // folder's WakeBlocks and RunDetail.
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import TableShell from '$kit/ui/table-shell.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import DetailSheet from '$kit/ui/detail-sheet.svelte';
  import { dateTime } from '$kit/format/time';
  import { plural } from '$kit/format/number';
  import { cn } from '$lib/utils';
  import { WAKE_END_LABEL, WAKE_END_VARIANT, wakeOutcome, type ExtractionRun, type OwnerNote, type Wake } from './initiation-model';
  import type { InitiationView } from './initiation-view.svelte';
  import DayGroups from '../DayGroups.svelte';
  import WakeBlocks from './WakeBlocks.svelte';
  import RunDetail from './RunDetail.svelte';

  /** many: more than one day shown, the lists grouped by day. onevent: open the event a wake's message became, in the
   * page's own panel. */
  let { c, list, many, onevent }: { c: InitiationView; list: 'wakes' | 'runs'; many: boolean; onevent: (id: string) => void } =
    $props();
  const these = $derived(many ? 'these days' : 'this day');
</script>

{#snippet noteCell(note: OwnerNote)}
  {#if note.verdict}
    <Badge variant={note.verdict === 'right' ? 'secondary' : 'destructive'}>{note.verdict === 'right' ? 'Right' : 'Wrong'}</Badge>
  {:else}
    <span class="text-muted-foreground">—</span>
  {/if}
{/snippet}

{#snippet wakesTable(wakes: Wake[])}
  <TableShell>
    <Table.Root>
      <Table.Header>
        <Table.Row>
          <Table.Head class="w-48">Time</Table.Head>
          <Table.Head class="w-28">Person</Table.Head>
          <Table.Head class="w-44">Ended</Table.Head>
          <Table.Head>Message</Table.Head>
          <Table.Head class="w-28">Note</Table.Head>
        </Table.Row>
      </Table.Header>
      <Table.Body>
        {#each wakes as w (w.id)}
          <Table.Row class="cursor-pointer" onclick={() => c.show(w.id)}>
            <Table.Cell class="tabular-nums text-muted-foreground">{dateTime(w.at, { now: c.now })}</Table.Cell>
            <Table.Cell class="font-medium">{w.person}</Table.Cell>
            <Table.Cell><Badge variant={WAKE_END_VARIANT[w.ended]}>{WAKE_END_LABEL[w.ended]}</Badge></Table.Cell>
            <Table.Cell class={cn('max-w-0 truncate', !w.message && 'text-muted-foreground')} title={wakeOutcome(w)}>{wakeOutcome(w)}</Table.Cell>
            <Table.Cell>{@render noteCell(w.note)}</Table.Cell>
          </Table.Row>
        {/each}
      </Table.Body>
    </Table.Root>
  </TableShell>
{/snippet}

{#snippet runsTable(runs: ExtractionRun[])}
  <TableShell>
    <Table.Root>
      <Table.Header>
        <Table.Row>
          <Table.Head class="w-48">Time</Table.Head>
          <Table.Head class="w-28">Person</Table.Head>
          <Table.Head class="w-36">Exchanges read</Table.Head>
          <Table.Head class="w-20">Edits</Table.Head>
          <Table.Head>First edit</Table.Head>
          <Table.Head class="w-28">Note</Table.Head>
        </Table.Row>
      </Table.Header>
      <Table.Body>
        {#each runs as r (r.id)}
          <Table.Row class="cursor-pointer" onclick={() => c.show(r.id)}>
            <Table.Cell class="tabular-nums text-muted-foreground">{dateTime(r.at, { now: c.now })}</Table.Cell>
            <Table.Cell class="font-medium">{r.person}</Table.Cell>
            <Table.Cell class="tabular-nums">{r.exchanges.length}</Table.Cell>
            <Table.Cell class="tabular-nums">{r.edits.length}</Table.Cell>
            <Table.Cell class="max-w-0 truncate" title={r.edits[0]?.what}>{r.edits[0] ? `${r.edits[0].kind}: ${r.edits[0].what}` : ''}</Table.Cell>
            <Table.Cell>{@render noteCell(r.note)}</Table.Cell>
          </Table.Row>
        {/each}
      </Table.Body>
    </Table.Root>
  </TableShell>
{/snippet}

<div class="grid gap-3">
  {#if list === 'wakes'}
    <ResourceView
      resource={c.wakesData}
      empty={() => c.wakes.length === 0}
      emptyMessage="No wakes {these}"
      errorTitle="Could not read the wakes"
      loadingLabel="Reading the wakes…"
    >
      {#snippet children(_data)}
        <DayGroups items={c.wakes} {many} now={c.now}>
          {#snippet children(wakes)}{@render wakesTable(wakes)}{/snippet}
        </DayGroups>
      {/snippet}
    </ResourceView>
  {:else}
    <ResourceView
      resource={c.runsData}
      empty={() => c.runs.length === 0}
      emptyMessage="No runs {these}"
      errorTitle="Could not read the runs"
      loadingLabel="Reading the runs…"
    >
      {#snippet children(_data)}
        <DayGroups items={c.runs} {many} now={c.now}>
          {#snippet children(runs)}{@render runsTable(runs)}{/snippet}
        </DayGroups>
      {/snippet}
    </ResourceView>
  {/if}
</div>

<DetailSheet
  bind:open={() => c.openWake !== null || c.openRun !== null, (v) => { if (!v) c.openId = null; }}
  class="data-[side=right]:sm:max-w-5xl"
  title={c.openWake
    ? `${c.openWake.person} · ${WAKE_END_LABEL[c.openWake.ended]}`
    : c.openRun
      ? `${c.openRun.person} · ${plural(c.openRun.edits.length, 'edit')}`
      : ''}
  description={c.openWake ? `Wake · ${dateTime(c.openWake.at, { now: c.now })}` : c.openRun ? `Memory extraction · ${dateTime(c.openRun.at, { now: c.now })}` : ''}
>
  {#key c.openId}
    {#if c.openWake}
      <WakeBlocks w={c.openWake} now={c.now} onnote={c.saveNote} steps={c.steps} {onevent} />
    {:else if c.openRun}
      <RunDetail r={c.openRun} now={c.now} onnote={c.saveNote} steps={c.steps} />
    {/if}
  {/key}
</DetailSheet>
