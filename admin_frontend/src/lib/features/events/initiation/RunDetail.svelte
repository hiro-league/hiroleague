<script lang="ts">
  // mockup
  // One run of memory extraction, in the side panel: the exchanges it read, what else it was given (About you and
  // short-term memory as they stood, the open asks), every edit it made (to About you, to short-term memory, to a
  // skill's record), then the owner's note. A part collapses, and stays collapsed from one run to the next.
  //
  // Built from: the UI kit's SectionLabel and TableShell; shadcn-svelte's Table, Badge and Button; Lucide's chevron;
  // this folder's OwnerNoteBox.
  import type { Snippet } from 'svelte';
  import { ChevronDown } from '@lucide/svelte';
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import TableShell from '$kit/ui/table-shell.svelte';
  import { dateTime, day } from '$kit/format/time';
  import { cn } from '$lib/utils';
  import OwnerNoteBox from './OwnerNoteBox.svelte';
  import type { ExtractionRun, OwnerNote } from './initiation-mock';

  interface Props {
    r: ExtractionRun;
    now: number;
    onnote: (n: OwnerNote) => void;
    /** The parts the owner collapsed, by part. */
    collapsed: Record<string, boolean>;
    ontoggle: (part: string) => void;
  }
  let { r, now, onnote, collapsed, ontoggle }: Props = $props();
</script>

{#snippet part(id: string, title: string, body: Snippet)}
  {@const closed = !!collapsed[id]}
  <div class="grid gap-3">
    <SectionLabel level={3}>
      {title}
      {#snippet actions()}
        <Button
          variant="ghost"
          size="icon-sm"
          class="size-6"
          aria-expanded={!closed}
          aria-controls="run-part-{id}"
          title={closed ? `Expand ${title}` : `Collapse ${title}`}
          onclick={() => ontoggle(id)}><ChevronDown class={cn('transition-transform', closed && '-rotate-90')} /></Button
        >
      {/snippet}
    </SectionLabel>
    <div id="run-part-{id}" hidden={closed}>{@render body()}</div>
  </div>
{/snippet}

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
  <div class="grid gap-4 sm:grid-cols-2">
    <div class="grid content-start gap-1.5">
      <span class="text-xs font-medium text-muted-foreground">About you, as it stood</span>
      {#each r.given.about as g (g.group)}
        <div class="text-sm">
          <span class="font-medium">{g.group}</span>
          <ul class="list-disc pl-5 text-muted-foreground">
            {#each g.facts as f (f)}<li>{f}</li>{/each}
          </ul>
        </div>
      {:else}
        <span class="text-sm text-muted-foreground">Nothing yet</span>
      {/each}
    </div>
    <div class="grid content-start gap-4">
      <div class="grid gap-1.5">
        <span class="text-xs font-medium text-muted-foreground">Short-term, as it stood</span>
        <ul class="list-disc pl-5 text-sm text-muted-foreground">
          {#each r.given.items as m (m)}<li>{m}</li>{:else}<li class="list-none">Nothing</li>{/each}
        </ul>
      </div>
      <div class="grid gap-1.5">
        <span class="text-xs font-medium text-muted-foreground">Open asks of About you</span>
        <ul class="list-disc pl-5 text-sm text-muted-foreground">
          {#each r.given.asks as a (a)}<li>{a}</li>{:else}<li class="list-none">None</li>{/each}
        </ul>
      </div>
      <div class="grid gap-1.5">
        <span class="text-xs font-medium text-muted-foreground">Date</span>
        <span class="text-sm text-muted-foreground">{day(r.at, now)}</span>
      </div>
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
            </Table.Cell>
          </Table.Row>
        {/each}
      </Table.Body>
    </Table.Root>
  </TableShell>
{/snippet}

<div class="grid gap-6">
  <span class="text-xs text-muted-foreground">took {r.took} · AI: {r.ai}</span>
  {@render part('exchanges', 'Exchanges read', exchanges)}
  {@render part('given', 'Also given', given)}
  {@render part('edits', 'Edits', edits)}
  <OwnerNoteBox note={r.note} onsave={onnote} />
</div>
