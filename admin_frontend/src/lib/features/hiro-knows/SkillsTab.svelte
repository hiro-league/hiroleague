<script lang="ts">
  // The Memories page's "Skills" tab (Hiro Row 1 - Mind B): a sub tab per skill, with what is about the person picked:
  // its status and the questions it asked them. The skill itself (its switch, when it applies, its text) is in
  // Settings → Skills and tools. Read from the core; nothing is edited here.
  //
  // Built from: the UI kit's ResourceView, Subtabs, Panel, SectionLabel and TableShell; shadcn-svelte's Table and
  // Badge; the admin's DetailFieldGrid.
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import Subtabs from '$kit/ui/subtabs.svelte';
  import Panel from '$kit/ui/panel.svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import TableShell from '$kit/ui/table-shell.svelte';
  import { day } from '$kit/format/time';
  import DetailFieldGrid from '$lib/components/page/DetailFieldGrid.svelte';
  import type { PersonSkills } from './person-skills.svelte';
  import { endingOf } from './skills-model';

  let { c }: { c: PersonSkills } = $props();
</script>

<ResourceView resource={c.known} empty={(d) => !d?.skills.length} emptyMessage="No skills" errorTitle="Could not load the skills">
  {#snippet children()}
    {@const s = c.skill}
    {#if s}
    <div class="grid gap-3">
      <Subtabs ariaLabel="Skills" tabs={c.skills.map((k) => ({ id: k.id, label: k.name }))} active={s.id} onSelect={(id) => (c.picked = id)} />
      {#key s.id}
        <Panel>
          <div class="grid gap-5">
            <DetailFieldGrid
              rows={[
                { label: 'Status', value: s.status || 'None', wrap: true }
              ]}
            />
            <div class="grid gap-2">
              <SectionLabel level={3}>Questions</SectionLabel>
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
                        {@const ending = endingOf(e)}
                        <Table.Row>
                          <Table.Cell class="whitespace-normal font-medium">{e.what}</Table.Cell>
                          <Table.Cell class="text-muted-foreground">{day(e.started_at)}</Table.Cell>
                          <Table.Cell><Badge variant={ending.variant}>{ending.label}</Badge></Table.Cell>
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
      {/key}
    </div>
    {/if}
  {/snippet}
</ResourceView>
