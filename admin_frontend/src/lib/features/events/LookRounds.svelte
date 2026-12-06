<script lang="ts">
  // The Events page's "Reminder looks" tab: each round of next looks, when the reminder agent read the reminders whose
  // next look had come, in one AI call (how long it took, the call, and its story in Logs). Per reminder: what it read
  // and what came of it (nothing to say yet and the next look, a check-in, its words rewritten, closed, or why it
  // wasn't kept).
  //
  // Built from: the UI kit's Panel and TableShell; shadcn-svelte's Table and Badge.
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import Panel from '$kit/ui/panel.svelte';
  import TableShell from '$kit/ui/table-shell.svelte';
  import { dateTime } from '$kit/format/time';
  import { plural } from '$kit/format/number';
  import { lookOutcomeLabel, storyLink, type LookRound } from './events-model';

  let { rounds, now }: { rounds: LookRound[]; now: number } = $props();

  const VARIANT: Record<string, 'outline' | 'default' | 'secondary' | 'warning'> = {
    nothing_yet: 'outline',
    check_in: 'default',
    changed: 'secondary',
    over: 'secondary',
    skipped: 'warning',
    left_out: 'warning',
    not_read: 'warning'
  };
</script>

<div class="grid gap-4">
  {#each rounds as round (round.id)}
    <Panel title="{dateTime(round.at, { now })} · {plural(round.items.length, 'reminder')} · {round.person}">
      {#snippet details()}
        Took {round.took} · {round.ai} · {round.outcome} ·
        <a href={storyLink(round.storyId)} class="text-primary hover:underline">Its story in Logs</a>
      {/snippet}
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
            {#each round.items as item (item.id)}
              <Table.Row>
                <Table.Cell class="whitespace-normal font-medium">{item.reminder}</Table.Cell>
                <Table.Cell class="whitespace-normal text-muted-foreground">{item.read.join(', ')}</Table.Cell>
                <Table.Cell><Badge variant={VARIANT[item.outcome] ?? 'outline'}>{lookOutcomeLabel(item.outcome)}</Badge></Table.Cell>
                <Table.Cell class="whitespace-normal">{item.result}</Table.Cell>
              </Table.Row>
            {/each}
          </Table.Body>
        </Table.Root>
      </TableShell>
    </Panel>
  {/each}
</div>
