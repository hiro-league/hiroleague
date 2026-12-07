<script lang="ts">
  // mockup
  // The Memories page's "Short-term" tab (Hiro Row 1 - Mind B): what is on the mind of the person picked. Per item:
  // what it is, its kind, its weight, its own date, the day the person last spoke of it and the day it stops
  // mattering. An item opens in a side panel, where it is corrected or removed.
  //
  // Built from: the UI kit's TableShell, EmptyState, EditorSheet, Field, PickSelect, Segmented and DateField;
  // shadcn-svelte's Table, Badge and Textarea; Lucide's Bell.
  import { Bell } from '@lucide/svelte';
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Textarea } from '$kit/components/ui/textarea/index.js';
  import TableShell from '$kit/ui/table-shell.svelte';
  import EmptyState from '$kit/ui/empty-state.svelte';
  import EditorSheet from '$kit/ui/editor-sheet.svelte';
  import Field from '$kit/ui/field.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import DateField from '$kit/ui/date-field.svelte';
  import { day, dayOf } from '$kit/format/time';
  import { dayKey } from '$lib/features/events/events-model';
  import { KIND_LABEL, WEIGHT_LABEL, type ItemKind, type ItemWeight } from './hiro-knows-mock';
  import type { HiroKnowsTabs } from './hiro-knows-tabs.svelte';

  let { c }: { c: HiroKnowsTabs } = $props();
  const uid = $props.id();

  const WEIGHT_VARIANT = { minor: 'outline', normal: 'secondary', major: 'default' } as const;
  const kinds = (Object.keys(KIND_LABEL) as ItemKind[]).map((k) => ({ value: k, label: KIND_LABEL[k] }));
  const weights = (Object.keys(WEIGHT_LABEL) as ItemWeight[]).map((w) => ({ value: w, label: WEIGHT_LABEL[w] }));
  const key = (t: number | null) => (t === null ? '' : dayKey(new Date(t)));
  const time = (v: string) => dayOf(v).getTime();
</script>

{#if c.items.length}
  <TableShell>
    <Table.Root>
      <Table.Header>
        <Table.Row>
          <Table.Head>Item</Table.Head>
          <Table.Head class="w-28">Kind</Table.Head>
          <Table.Head class="w-24">Weight</Table.Head>
          <Table.Head class="w-36">Date</Table.Head>
          <Table.Head class="w-36">Last spoken of</Table.Head>
          <Table.Head class="w-36">Stops mattering</Table.Head>
        </Table.Row>
      </Table.Header>
      <Table.Body>
        {#each c.items as i (i.id)}
          <Table.Row class="cursor-pointer" onclick={() => c.editItem(i)}>
            <Table.Cell class="whitespace-normal font-medium">
              <span class="flex flex-wrap items-center gap-2">
                {i.what}
                {#if i.outcomeUnknown}<Badge variant="warning">Outcome not known</Badge>{/if}
                {#if i.hasReminder}<span class="text-muted-foreground" title="Has a reminder"><Bell class="size-3.5" aria-label="Has a reminder" /></span>{/if}
              </span>
            </Table.Cell>
            <Table.Cell>{KIND_LABEL[i.kind]}</Table.Cell>
            <Table.Cell><Badge variant={WEIGHT_VARIANT[i.weight]}>{WEIGHT_LABEL[i.weight]}</Badge></Table.Cell>
            <Table.Cell>{i.date === null ? '—' : day(i.date, c.now)}</Table.Cell>
            <Table.Cell class="text-muted-foreground">{day(i.lastSpoken, c.now)}</Table.Cell>
            <Table.Cell class="text-muted-foreground">{day(i.until, c.now)}</Table.Cell>
          </Table.Row>
        {/each}
      </Table.Body>
    </Table.Root>
  </TableShell>
{:else}
  <EmptyState message="No items" />
{/if}

<EditorSheet
  bind:open={c.itemOpen}
  title="Item"
  saveLabel="Save"
  canSave={c.item.dirty && !!c.item.value?.what.trim()}
  dirty={c.item.dirty}
  onsave={() => void c.item.save()}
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
      <DateField value={key(i.date)} clearable onchange={(v) => (i.date = v ? time(v) : null)} />
    </Field>
    <Field label="Stops mattering">
      <DateField value={key(i.until)} onchange={(v) => (i.until = time(v))} />
    </Field>
  {/if}
</EditorSheet>
