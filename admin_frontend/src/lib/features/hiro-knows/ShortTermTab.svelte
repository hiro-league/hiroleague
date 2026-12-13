<script lang="ts">
  // The Memories page's "Short-term" tab (Hiro Row 1 - Mind B): what is on the mind of the person picked, from the
  // core, the last spoken of first. Per item: what it is, its kind, its weight, its own date, the days the person and
  // Hiro spoke of it (each one's first day, last day and count) and the day it stops mattering. An item opens in a side panel, where it is corrected or removed.
  // Under them, dimmed, the items that are over (closed, expired, or left when short-term memory was full), the last
  // ended first, each saying how and when it ended: kept a while to be seen, never read in a turn, not corrected.
  //
  // Built from: the UI kit's ResourceView, TableShell, EditorSheet, Field, PickSelect, Segmented and DateField;
  // shadcn-svelte's Table, Badge and Textarea.
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Textarea } from '$kit/components/ui/textarea/index.js';
  import TableShell from '$kit/ui/table-shell.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import EditorSheet from '$kit/ui/editor-sheet.svelte';
  import Field from '$kit/ui/field.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import DateField from '$kit/ui/date-field.svelte';
  import { day, dayOf } from '$kit/format/time';
  import type { ItemKind, ItemWeight } from '$lib/api/person-memory';
  import HelpTip from '$kit/ui/help-tip.svelte';
  import { KIND_LABEL, OVER_HELP, OVER_LABEL, WEIGHT_LABEL, overWords, voiceWords } from './hiro-knows-model';
  import type { HiroKnowsTabs } from './hiro-knows-tabs.svelte';

  let { c }: { c: HiroKnowsTabs } = $props();
  const uid = $props.id();

  const WEIGHT_VARIANT = { minor: 'outline', normal: 'secondary', major: 'default' } as const;
  const kinds = (Object.keys(KIND_LABEL) as ItemKind[]).map((k) => ({ value: k, label: KIND_LABEL[k] }));
  const weights = (Object.keys(WEIGHT_LABEL) as ItemWeight[]).map((w) => ({ value: w, label: WEIGHT_LABEL[w] }));
  /** A day as the list says it ("Today", "Tue, Dec 8"), told from the house's day; a dash for none. */
  const said = (d: string) => (d ? day(dayOf(d), c.now) : '—');
</script>

<ResourceView resource={c.known} empty={(d) => !d?.items.length && !d?.over.length} emptyMessage="No items" errorTitle="Could not load what Hiro knows">
  {#snippet children(known)}
  <TableShell>
    <Table.Root>
      <Table.Header>
        <Table.Row>
          <Table.Head>Item</Table.Head>
          <Table.Head class="w-28">Kind</Table.Head>
          <Table.Head class="w-24">Weight</Table.Head>
          <Table.Head class="w-36">Date</Table.Head>
          <Table.Head class="w-44">Spoken of by {known?.name || 'person'}</Table.Head>
          <Table.Head class="w-44">Spoken of by Hiro</Table.Head>
          <Table.Head class="w-36">Stops mattering</Table.Head>
        </Table.Row>
      </Table.Header>
      <Table.Body>
        {#each known?.items ?? [] as i (i.id)}
          <Table.Row class="cursor-pointer" onclick={() => c.editItem(i)}>
            <Table.Cell class="whitespace-normal font-medium">
              <span class="flex flex-wrap items-center gap-2">
                {i.what}
                {#if i.state === 'outcome_not_known'}<Badge variant="warning">Outcome not known</Badge>{/if}
              </span>
            </Table.Cell>
            <Table.Cell>{KIND_LABEL[i.kind]}</Table.Cell>
            <Table.Cell><Badge variant={WEIGHT_VARIANT[i.weight]}>{WEIGHT_LABEL[i.weight]}</Badge></Table.Cell>
            <Table.Cell>{said(i.own_date)}</Table.Cell>
            <Table.Cell class="whitespace-normal text-muted-foreground">{voiceWords(i.person_days, i.said_on, i.last_spoken_of, said)}</Table.Cell>
            <Table.Cell class="whitespace-normal text-muted-foreground">{voiceWords(i.hiro_days, i.hiro_first, i.hiro_last, said)}</Table.Cell>
            <Table.Cell class="text-muted-foreground">{said(i.matters_until)}</Table.Cell>
          </Table.Row>
        {/each}
        {#each known?.over ?? [] as i (i.id)}
          {#if i.state === 'closed' || i.state === 'expired' || i.state === 'left'}
            <Table.Row class="text-muted-foreground opacity-60">
              <Table.Cell class="whitespace-normal">
                <span class="flex flex-wrap items-center gap-2">
                  <span class="line-through">{i.what}</span>
                  <Badge variant="outline">{overWords(i.state, i.ended_on, said)}</Badge>
                  <HelpTip text={OVER_HELP[i.state]} label={OVER_LABEL[i.state].toLowerCase()} />
                </span>
              </Table.Cell>
              <Table.Cell>{KIND_LABEL[i.kind]}</Table.Cell>
              <Table.Cell><Badge variant="outline">{WEIGHT_LABEL[i.weight]}</Badge></Table.Cell>
              <Table.Cell>{said(i.own_date)}</Table.Cell>
              <Table.Cell class="whitespace-normal">{voiceWords(i.person_days, i.said_on, i.last_spoken_of, said)}</Table.Cell>
              <Table.Cell class="whitespace-normal">{voiceWords(i.hiro_days, i.hiro_first, i.hiro_last, said)}</Table.Cell>
              <Table.Cell>{said(i.matters_until)}</Table.Cell>
            </Table.Row>
          {/if}
        {/each}
      </Table.Body>
    </Table.Root>
  </TableShell>
  {/snippet}
</ResourceView>

<EditorSheet
  bind:open={c.itemOpen}
  title="Item"
  saveLabel="Save"
  canSave={c.item.dirty && !!c.item.value?.what.trim() && !c.item.action.busy}
  dirty={c.item.dirty}
  error={c.item.action.error || c.removing.error}
  onsave={() => void c.saveItem()}
  remove={{ title: 'Delete this item?', description: 'Hiro no longer has it in mind.', onconfirm: c.removeItem }}
>
  {#if c.item.value}
    {@const i = c.item.value}
    <Field label="Item" for="{uid}-what">
      <Textarea id="{uid}-what" rows={2} bind:value={i.what} />
    </Field>
    <Field label="Kind">
      <PickSelect label="Kind" value={i.kind} options={kinds} onchange={(v) => (i.kind = v as ItemKind)} />
    </Field>
    <Field label="Weight">
      <Segmented label="Weight" size="sm" options={weights} value={i.weight} onchange={(v) => (i.weight = v)} />
    </Field>
    <Field label="Date">
      <DateField value={i.own_date} clearable onchange={(v) => (i.own_date = v)} />
    </Field>
    <Field label="Stops mattering">
      <DateField value={i.matters_until} onchange={(v) => (i.matters_until = v)} />
    </Field>
  {/if}
</EditorSheet>
