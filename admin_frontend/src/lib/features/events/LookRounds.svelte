<script lang="ts">
  // mockup: the Events page's "Reminder looks" tab: each round of next looks, when the reminder agent read the
  // reminders whose next look had come, in one AI call. Per reminder: what it read and what came of it (nothing to say
  // yet and the next look, a check-in, its words rewritten, or closed).
  //
  // Built from: the UI kit's Panel and TableShell; shadcn-svelte's Table and Badge.
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import Panel from '$kit/ui/panel.svelte';
  import TableShell from '$kit/ui/table-shell.svelte';
  import { dateTime } from '$kit/format/time';
  import { LOOK_OUTCOME_LABEL, type LookRound } from './events-model';

  let { rounds, now }: { rounds: LookRound[]; now: number } = $props();

  const VARIANT = { nothing: 'outline', checkin: 'default', rewrote: 'secondary', closed: 'secondary' } as const;
</script>

<div class="grid gap-4">
  {#each rounds as round (round.id)}
    <Panel title="{dateTime(round.at, { now })} · {round.items.length} reminders" description="Took {round.took} · {round.ai} · Story: {round.story}">
      <TableShell>
        <Table.Root>
          <Table.Header>
            <Table.Row>
              <Table.Head>Reminder</Table.Head>
              <Table.Head class="w-64">Read</Table.Head>
              <Table.Head class="w-40">Outcome</Table.Head>
              <Table.Head>What it did</Table.Head>
            </Table.Row>
          </Table.Header>
          <Table.Body>
            {#each round.items as item (item.reminder)}
              <Table.Row>
                <Table.Cell class="whitespace-normal font-medium">{item.reminder}</Table.Cell>
                <Table.Cell class="whitespace-normal text-muted-foreground">{item.read.join(', ')}</Table.Cell>
                <Table.Cell><Badge variant={VARIANT[item.outcome]}>{LOOK_OUTCOME_LABEL[item.outcome]}</Badge></Table.Cell>
                <Table.Cell class="whitespace-normal">{item.result}</Table.Cell>
              </Table.Row>
            {/each}
          </Table.Body>
        </Table.Root>
      </TableShell>
    </Panel>
  {/each}
</div>
