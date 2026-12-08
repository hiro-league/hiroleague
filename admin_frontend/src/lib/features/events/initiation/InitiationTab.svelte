<script lang="ts">
  // mockup
  // The Events page's Initiation tab (Hiro Row 1 - Mind B, phase 1), on mock data: a row per wake of the time trigger
  // (when, for whom, how it ended, its message, the owner's note) and the list of memory extraction's runs. Both lists
  // filter by person. A row opens in the side panel with its blocks, where the owner leaves a note.
  //
  // Built from: the UI kit's Subtabs, MockupBadge, TableShell and DetailSheet; shadcn-svelte's Table, Badge and Toggle Group; this
  // folder's WakeBlocks and RunDetail.
  import * as Table from '$kit/components/ui/table/index.js';
  import * as ToggleGroup from '$kit/components/ui/toggle-group/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import Subtabs from '$kit/ui/subtabs.svelte';
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
  import TableShell from '$kit/ui/table-shell.svelte';
  import DetailSheet from '$kit/ui/detail-sheet.svelte';
  import { dateTime } from '$kit/format/time';
  import { plural } from '$kit/format/number';
  import { cn } from '$lib/utils';
  import { personName } from '$lib/features/hiro-knows/hiro-knows-mock';
  import { WAKE_END_LABEL, type OwnerNote, type Wake } from './initiation-mock';
  import type { InitiationView } from './initiation-view.svelte';
  import WakeBlocks from './WakeBlocks.svelte';
  import RunDetail from './RunDetail.svelte';

  let { c }: { c: InitiationView } = $props();

  const END_VARIANT = { held: 'warning', quiet: 'outline', sent: 'default' } as const;
  const ALL = 'all';
  const ITEM = 'h-7 px-2.5 text-xs data-[state=on]:border-primary data-[state=on]:bg-primary/15 data-[state=on]:text-foreground';
  /** A click on All (or unpicking the last one) clears the filter; any other drops All. As the Events tab's filters. */
  const picked = (on: string[], next: string[]) => (on.length > 0 && next.includes(ALL) ? [] : next.filter((v) => v !== ALL));
  /** What a wake gave out, for its row: the message, or why none was written. */
  const outcome = (w: Wake) => w.message?.text ?? w.decision?.reason ?? w.gate.checks.find((c) => c.answer === 'wait')?.why ?? '';
  const lists = $derived([
    { id: 'wakes' as const, label: 'Wakes', count: c.wakes.length },
    { id: 'runs' as const, label: 'Memory extraction', count: c.runs.length }
  ]);
</script>

{#snippet noteCell(note: OwnerNote)}
  {#if note.verdict}
    <Badge variant={note.verdict === 'right' ? 'secondary' : 'destructive'}>{note.verdict === 'right' ? 'Right' : 'Wrong'}</Badge>
  {:else}
    <span class="text-muted-foreground">—</span>
  {/if}
{/snippet}

<div class="grid gap-3">
  <Subtabs ariaLabel="Initiation lists" tabs={lists} active={c.list} onSelect={(id) => (c.list = id)}>
    {#snippet toolbar()}
      <div class="mb-2 flex items-center gap-3">
        <ToggleGroup.Root
          type="multiple"
          variant="outline"
          size="sm"
          spacing={1}
          aria-label="Person"
          bind:value={() => (c.persons.length ? c.persons : [ALL]), (next: string[]) => (c.persons = picked(c.persons, next))}
        >
          <ToggleGroup.Item value={ALL} class={ITEM}>All</ToggleGroup.Item>
          {#each c.people as p (p.id)}
            <ToggleGroup.Item value={p.id} class={ITEM}>{p.name}</ToggleGroup.Item>
          {/each}
        </ToggleGroup.Root>
        <MockupBadge />
      </div>
    {/snippet}
  </Subtabs>

  {#if c.list === 'wakes'}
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
          {#each c.wakes as w (w.id)}
            <Table.Row class="cursor-pointer" onclick={() => c.show(w.id)}>
              <Table.Cell class="tabular-nums text-muted-foreground">{dateTime(w.at, { now: c.now })}</Table.Cell>
              <Table.Cell class="font-medium">{personName(w.person)}</Table.Cell>
              <Table.Cell><Badge variant={END_VARIANT[w.ended]}>{WAKE_END_LABEL[w.ended]}</Badge></Table.Cell>
              <Table.Cell class={cn('max-w-0 truncate', !w.message && 'text-muted-foreground')} title={outcome(w)}>{outcome(w)}</Table.Cell>
              <Table.Cell>{@render noteCell(w.note)}</Table.Cell>
            </Table.Row>
          {/each}
        </Table.Body>
      </Table.Root>
    </TableShell>
  {:else}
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
          {#each c.runs as r (r.id)}
            <Table.Row class="cursor-pointer" onclick={() => c.show(r.id)}>
              <Table.Cell class="tabular-nums text-muted-foreground">{dateTime(r.at, { now: c.now })}</Table.Cell>
              <Table.Cell class="font-medium">{personName(r.person)}</Table.Cell>
              <Table.Cell class="tabular-nums">{r.exchanges.length}</Table.Cell>
              <Table.Cell class="tabular-nums">{r.edits.length}</Table.Cell>
              <Table.Cell class="max-w-0 truncate" title={r.edits[0]?.what}>{r.edits[0] ? `${r.edits[0].kind}: ${r.edits[0].what}` : ''}</Table.Cell>
              <Table.Cell>{@render noteCell(r.note)}</Table.Cell>
            </Table.Row>
          {/each}
        </Table.Body>
      </Table.Root>
    </TableShell>
  {/if}
</div>

<DetailSheet
  bind:open={() => c.openWake !== null || c.openRun !== null, (v) => { if (!v) c.openId = null; }}
  class="data-[side=right]:sm:max-w-5xl"
  title={c.openWake
    ? `${personName(c.openWake.person)} · ${WAKE_END_LABEL[c.openWake.ended]}`
    : c.openRun
      ? `${personName(c.openRun.person)} · ${plural(c.openRun.edits.length, 'edit')}`
      : ''}
  description={c.openWake ? `Wake · ${dateTime(c.openWake.at, { now: c.now })}` : c.openRun ? `Memory extraction · ${dateTime(c.openRun.at, { now: c.now })}` : ''}
>
  {#key c.openId}
    {#if c.openWake}
      <WakeBlocks w={c.openWake} now={c.now} onnote={c.saveNote} collapsed={c.collapsed} ontoggle={c.toggleStep} />
    {:else if c.openRun}
      <RunDetail r={c.openRun} now={c.now} onnote={c.saveNote} collapsed={c.collapsed} ontoggle={c.toggleStep} />
    {/if}
  {/key}
</DetailSheet>
