<script lang="ts">
  // mockup
  // One run of memory extraction, in the side panel: the exchanges it read, what else it was given (About you and
  // short-term memory as they stood, the open asks), every edit it made (to About you, to short-term memory, to a
  // skill's record), then the owner's note. A click on a part's name or its chevron collapses it, and it stays
  // collapsed from one run to the next.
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
  import { GROUP_BODY, GROUP_HEAD } from './panel-class';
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
      <button type="button" class="uppercase hover:text-foreground" aria-expanded={!closed} aria-controls="run-part-{id}" onclick={() => ontoggle(id)}>{title}</button>
      {#snippet actions()}
        <Button
          variant="ghost"
          size="icon-sm"
          class="size-6"
          tabindex={-1}
          aria-hidden="true"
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
  <div class="grid gap-5 sm:grid-cols-2">
    <section class="grid content-start gap-1.5">
      <h4 class={GROUP_HEAD}>About you, as it stood</h4>
      <div class={GROUP_BODY}>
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
    </section>
    <div class="grid content-start gap-5">
      <section class="grid gap-1.5">
        <h4 class={GROUP_HEAD}>Short-term, as it stood</h4>
        <ul class={cn(GROUP_BODY, 'list-disc gap-0 pl-7 text-sm text-muted-foreground')}>
          {#each r.given.items as m (m)}<li>{m}</li>{:else}<li class="list-none">Nothing</li>{/each}
        </ul>
      </section>
      <section class="grid gap-1.5">
        <h4 class={GROUP_HEAD}>Open asks of About you</h4>
        <ul class={cn(GROUP_BODY, 'list-disc gap-0 pl-7 text-sm text-muted-foreground')}>
          {#each r.given.asks as a (a)}<li>{a}</li>{:else}<li class="list-none">None</li>{/each}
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
