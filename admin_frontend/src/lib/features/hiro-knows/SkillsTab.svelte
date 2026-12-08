<script lang="ts">
  // mockup
  // The Memories page's "Skills" tab (Hiro Row 1 - Mind B): each skill with the parts the design gives it: when it
  // applies (its index line), its status for the person picked, its text, and its record with that person. About you
  // is the design's one skill; Evening wind-down is made up, to show two.
  //
  // Built from: the UI kit's Panel, SectionLabel and TableShell; shadcn-svelte's Table and Badge; the admin's
  // DetailFieldGrid.
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import Panel from '$kit/ui/panel.svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import TableShell from '$kit/ui/table-shell.svelte';
  import { day } from '$kit/format/time';
  import DetailFieldGrid from '$lib/components/page/DetailFieldGrid.svelte';
  import { ASK_END_LABEL } from './hiro-knows-mock';
  import type { HiroKnowsTabs } from './hiro-knows-tabs.svelte';

  let { c }: { c: HiroKnowsTabs } = $props();

  const END_VARIANT = { open: 'warning', answered: 'secondary', refused: 'outline' } as const;
</script>

<div class="grid gap-4">
  {#each c.known.skills as s (s.id)}
    <Panel title={s.name}>
      <div class="grid gap-5">
        <DetailFieldGrid
          rows={[
            { label: 'When it applies', value: s.applies, wrap: true },
            { label: 'Status', value: s.status, wrap: true }
          ]}
        />
        <div class="grid gap-2">
          <SectionLabel level={3}>Text</SectionLabel>
          <p class="rounded-md border bg-muted/30 px-3 py-2.5 text-sm whitespace-pre-wrap">{s.text}</p>
        </div>
        <div class="grid gap-2">
          <SectionLabel level={3}>Record</SectionLabel>
          {#if s.record.length}
            <TableShell>
              <Table.Root>
                <Table.Header>
                  <Table.Row>
                    <Table.Head>Question</Table.Head>
                    <Table.Head class="w-40">Asked</Table.Head>
                    <Table.Head class="w-32">Ended</Table.Head>
                  </Table.Row>
                </Table.Header>
                <Table.Body>
                  {#each s.record as e (e.id)}
                    <Table.Row>
                      <Table.Cell class="whitespace-normal font-medium">{e.what}</Table.Cell>
                      <Table.Cell class="text-muted-foreground">{day(e.at, c.now)}</Table.Cell>
                      <Table.Cell><Badge variant={END_VARIANT[e.ended]}>{ASK_END_LABEL[e.ended]}</Badge></Table.Cell>
                    </Table.Row>
                  {/each}
                </Table.Body>
              </Table.Root>
            </TableShell>
          {:else}
            <p class="text-sm text-muted-foreground">Nothing yet</p>
          {/if}
        </div>
      </div>
    </Panel>
  {/each}
</div>
