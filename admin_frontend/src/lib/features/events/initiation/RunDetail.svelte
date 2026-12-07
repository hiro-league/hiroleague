<script lang="ts">
  // mockup
  // One run of memory extraction, in the side panel: the exchanges it read, every edit it made (to About you, to
  // short-term memory, to a skill's record), then the owner's note.
  //
  // Built from: the UI kit's SectionLabel and TableShell; shadcn-svelte's Table and Badge; this folder's OwnerNoteBox.
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import TableShell from '$kit/ui/table-shell.svelte';
  import { dateTime } from '$kit/format/time';
  import OwnerNoteBox from './OwnerNoteBox.svelte';
  import type { ExtractionRun, OwnerNote } from './initiation-mock';

  let { r, now, onnote }: { r: ExtractionRun; now: number; onnote: (n: OwnerNote) => void } = $props();
</script>

<div class="grid gap-6">
  <span class="text-xs text-muted-foreground">took {r.took} · AI: {r.ai}</span>

  <div class="grid gap-3">
    <SectionLabel level={3}>Exchanges read</SectionLabel>
    <ol class="grid gap-1.5">
      {#each r.exchanges as x, i (i)}
        <li class="grid grid-cols-[9rem_4rem_1fr] gap-3 text-sm">
          <span class="tabular-nums text-muted-foreground">{dateTime(x.at, { now })}</span>
          <span class="font-medium">{x.who}</span>
          <span>{x.text}</span>
        </li>
      {/each}
    </ol>
  </div>

  <div class="grid gap-3">
    <SectionLabel level={3}>Edits</SectionLabel>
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
  </div>

  <OwnerNoteBox note={r.note} onsave={onnote} />
</div>
