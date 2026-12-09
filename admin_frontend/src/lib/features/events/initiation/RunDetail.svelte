<script lang="ts">
  // One run of memory extraction (Hiro Row 1 - Mind B), in the side panel: the exchanges it read, what else it was
  // given (About you and short-term memory as they stood), what became of every edit it returned, then the owner's
  // note, under the strip that jumps to a block.
  //
  // Built from: the UI kit's TableShell; shadcn-svelte's Table and Badge; the Events page's JourneyStrip and
  // JourneyBlock; this folder's OwnerNoteBox.
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import TableShell from '$kit/ui/table-shell.svelte';
  import { dateTime, day } from '$kit/format/time';
  import { cn } from '$lib/utils';
  import OwnerNoteBox from './OwnerNoteBox.svelte';
  import { GROUP_BODY, GROUP_HEAD } from '../panel-class';
  import JourneyBlock from '../JourneyBlock.svelte';
  import JourneyStrip from '../JourneyStrip.svelte';
  import type { PanelSteps } from '../panel-steps.svelte';
  import type { FlowPath } from '../PathFlow.svelte';
  import type { ExtractionRun, OwnerNote } from './initiation-model';

  interface Props {
    r: ExtractionRun;
    now: number;
    onnote: (n: OwnerNote) => Promise<string>;
    steps: PanelSteps;
  }
  let { r, now, onnote, steps }: Props = $props();

  const blocks = $derived([
    { id: 'run-exchanges', label: 'Exchanges read', body: exchanges },
    { id: 'run-given', label: 'Also given', body: given },
    { id: 'run-edits', label: 'Edits', body: edits }
  ]);
  /** The run's path through the flow: the conversation's turns it read, then memory extraction. */
  const path: FlowPath = {
    messages: [{ id: 'run-exchanges', n: 1, label: 'Exchanges read' }],
    // the way the messages took to the turn: on the path, with no block of their own here
    hub: [],
    gate: [],
    turn: [{ id: 'run-exchanges', n: 1, label: 'Exchanges read' }],
    extraction: [
      { id: 'run-given', n: 2, label: 'Also given' },
      { id: 'run-edits', n: 3, label: 'Edits' }
    ]
  };
</script>

{#snippet exchanges()}
  <ol class="grid gap-1.5">
    {#each r.exchanges as x, i (i)}
      <li class="grid grid-cols-[9rem_4rem_1fr] gap-3 text-sm">
        <span class="tabular-nums text-muted-foreground">{dateTime(x.at, { now })}</span>
        <span class="font-medium">{x.who}</span>
        <span>{x.text}</span>
      </li>
    {/each}
  </ol>
{/snippet}

{#snippet given()}
  <div class="grid gap-5 sm:grid-cols-2">
    <section class="grid content-start gap-1.5">
      <h4 class={GROUP_HEAD}>About you, as it stood</h4>
      <div class={GROUP_BODY}>
        {#each r.given?.about ?? [] as g, gi (gi)}
          <div class="text-sm">
            <span class="font-medium">{g.group}</span>
            <ul class="list-disc pl-5 text-muted-foreground">
              {#each g.facts as f, i (i)}<li>{f}</li>{/each}
            </ul>
          </div>
        {:else}
          <span class="text-sm text-muted-foreground">Nothing yet</span>
        {/each}
      </div>
    </section>
    <div class="grid content-start gap-5">
      <section class="grid gap-1.5">
        <h4 class={GROUP_HEAD}>Short-term, as it stood</h4>
        <ul class={cn(GROUP_BODY, 'list-disc gap-0 pl-7 text-sm text-muted-foreground')}>
          {#each r.given?.items ?? [] as m, i (i)}<li>{m}</li>{:else}<li class="list-none">Nothing</li>{/each}
        </ul>
      </section>
      <section class="grid gap-1.5">
        <h4 class={GROUP_HEAD}>Open asks of About you</h4>
        <ul class={cn(GROUP_BODY, 'list-disc gap-0 pl-7 text-sm text-muted-foreground')}>
          {#each r.given?.asks ?? [] as a, i (i)}<li>{a}</li>{:else}<li class="list-none">None</li>{/each}
        </ul>
      </section>
      <section class="grid gap-1.5">
        <h4 class={GROUP_HEAD}>Date</h4>
        <span class={cn(GROUP_BODY, 'text-sm text-muted-foreground')}>{day(r.at, now)}</span>
      </section>
    </div>
  </div>
{/snippet}

{#snippet edits()}
  <TableShell>
    <Table.Root>
      <Table.Header>
        <Table.Row>
          <Table.Head class="w-36">Edit</Table.Head>
          <Table.Head class="w-44">Where</Table.Head>
          <Table.Head>What</Table.Head>
        </Table.Row>
      </Table.Header>
      <Table.Body>
        {#each r.edits as e, i (i)}
          <Table.Row>
            <Table.Cell><Badge variant="secondary">{e.kind}</Badge></Table.Cell>
            <Table.Cell class="text-muted-foreground">{e.where}</Table.Cell>
            <Table.Cell class="whitespace-normal">
              {e.what}
              {#if e.before}<span class="block text-xs text-muted-foreground">Before: {e.before}</span>{/if}
              {#if e.why}<span class="block text-xs text-warning">{e.why}</span>{/if}
            </Table.Cell>
          </Table.Row>
        {:else}
          <Table.Row><Table.Cell colspan={3} class="text-muted-foreground">{r.outcome || 'No edits'}</Table.Cell></Table.Row>
        {/each}
      </Table.Body>
    </Table.Root>
  </TableShell>
{/snippet}

<JourneyStrip {path} extras onjump={steps.open} />
<div class="grid gap-6">
  <ol class="grid gap-2">
    {#each blocks as b, i (b.id)}
      <JourneyBlock id={b.id} n={i + 1} title={b.label} closed={!!steps.collapsed[b.id]} ontoggle={() => steps.toggle(b.id)}>
        {#snippet meta()}
          {#if i === 2}<span class="text-xs text-muted-foreground">took {r.took}{r.ai ? ` · AI: ${r.ai}` : ''}</span>{/if}
        {/snippet}
        {@render b.body()}
      </JourneyBlock>
    {/each}
  </ol>
  <OwnerNoteBox note={r.note} onsave={onnote} />
</div>
