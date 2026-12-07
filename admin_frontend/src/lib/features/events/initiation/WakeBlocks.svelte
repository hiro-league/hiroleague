<script lang="ts">
  // mockup
  // One wake, in the side panel: its blocks in order (the trigger, the gate's answer, what the turn was shown, Hiro's
  // decision, the message, the answer), then the owner's note. A block the wake never reached is dashed.
  //
  // Built from: the UI kit's SectionLabel; shadcn-svelte's Table and Badge; the admin's DetailFieldGrid; this
  // folder's OwnerNoteBox. The numbered blocks follow EventJourney's "Through the parts".
  import type { Snippet } from 'svelte';
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import { dateTime } from '$kit/format/time';
  import DetailFieldGrid from '$lib/components/page/DetailFieldGrid.svelte';
  import { cn } from '$lib/utils';
  import { personName } from '$lib/features/hiro-knows/hiro-knows-mock';
  import OwnerNoteBox from './OwnerNoteBox.svelte';
  import type { OwnerNote, Wake } from './initiation-mock';

  let { w, now, onnote }: { w: Wake; now: number; onnote: (n: OwnerNote) => void } = $props();
</script>

{#snippet block(n: number, title: string, reached: boolean, body: Snippet)}
  <li class={cn('grid gap-2 rounded-md border px-3 py-2.5', !reached && 'border-dashed text-muted-foreground')}>
    <div class="flex items-center gap-3 text-sm">
      <span
        class={cn(
          'grid size-5 place-items-center rounded-full text-[11px] font-semibold tabular-nums',
          reached ? 'bg-primary text-primary-foreground' : 'border border-dashed'
        )}>{n}</span
      >
      <span class="font-medium">{title}</span>
      {#if !reached}<span class="text-xs">Not reached</span>{/if}
    </div>
    {#if reached}{@render body()}{/if}
  </li>
{/snippet}

{#snippet trigger()}
  <DetailFieldGrid
    rows={[
      [
        { label: 'Time', value: dateTime(w.at, { now }) },
        { label: 'Person', value: personName(w.person) }
      ],
      [
        { label: 'Character', value: 'Hiro' },
        { label: 'Frequency', value: w.frequency }
      ]
    ]}
  />
{/snippet}

{#snippet gate()}
  <p class={cn('text-sm', !w.gate.may && 'text-warning')}>
    {w.gate.may ? 'Hiro may start a conversation now' : `Nothing Hiro starts would pass until ${w.gate.until ? dateTime(w.gate.until, { now }) : 'later'}; no AI call was made`}
  </p>
  <Table.Root>
    <Table.Body>
      {#each w.gate.checks as c (c.rule)}
        <Table.Row>
          <Table.Cell class="w-56 py-1.5">{c.rule}</Table.Cell>
          <Table.Cell class="w-20 py-1.5"><Badge variant={c.answer === 'pass' ? 'secondary' : 'warning'}>{c.answer === 'pass' ? 'Pass' : 'Wait'}</Badge></Table.Cell>
          <Table.Cell class="py-1.5 whitespace-normal text-muted-foreground">{c.why}</Table.Cell>
        </Table.Row>
      {/each}
    </Table.Body>
  </Table.Root>
{/snippet}

{#snippet shown()}
  {#if w.shown}
    {@const s = w.shown}
    <DetailFieldGrid
      rows={[
        [
          { label: 'Date and hour', value: `${dateTime(w.at, { now })} · ${s.when}` },
          { label: 'Silence', value: s.silence }
        ]
      ]}
    />
    <div class="grid gap-4 sm:grid-cols-2">
      <div class="grid content-start gap-1.5">
        <span class="text-xs font-medium text-muted-foreground">About you</span>
        {#each s.about as g (g.group)}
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
          <span class="text-xs font-medium text-muted-foreground">Short-term</span>
          <ul class="list-disc pl-5 text-sm text-muted-foreground">
            {#each s.mind as m (m)}<li>{m}</li>{:else}<li class="list-none">Nothing</li>{/each}
          </ul>
        </div>
        <div class="grid gap-1.5">
          <span class="text-xs font-medium text-muted-foreground">Skills</span>
          {#each s.skills as k (k.name)}
            <p class="text-sm"><span class="font-medium">{k.name}</span> <span class="text-muted-foreground">· {k.status}</span></p>
          {/each}
        </div>
        <div class="grid gap-1.5">
          <span class="text-xs font-medium text-muted-foreground">Last starts</span>
          {#each s.starts as t (t.when)}
            <p class="text-sm">{t.when}: "{t.text}" <span class="text-muted-foreground">· {t.received}</span></p>
          {:else}
            <span class="text-sm text-muted-foreground">None</span>
          {/each}
        </div>
        <div class="grid gap-1.5">
          <span class="text-xs font-medium text-muted-foreground">How Hiro reaches out</span>
          <p class="text-sm text-muted-foreground">{s.way}</p>
        </div>
      </div>
    </div>
  {/if}
{/snippet}

{#snippet decision()}
  {#if w.decision}
    {@const d = w.decision}
    <div class="flex flex-wrap items-center gap-2 text-sm">
      <Badge variant={d.speak ? 'default' : 'outline'}>{d.speak ? 'Speak' : 'Stay quiet'}</Badge>
      <span class="text-xs text-muted-foreground">took {d.took} · AI: {d.ai}</span>
    </div>
    {#if d.speak}
      <DetailFieldGrid
        rows={[
          { label: 'Skill', value: d.skill ?? 'None' },
          { label: 'Intent', value: d.intent ?? '', wrap: true },
          { label: 'Why now', value: d.whyNow ?? '', wrap: true }
        ]}
      />
    {:else}
      <DetailFieldGrid rows={[{ label: 'Reason', value: d.reason ?? '', wrap: true }]} />
    {/if}
  {/if}
{/snippet}

{#snippet message()}
  {#if w.message}
    <p class="w-fit max-w-prose rounded-lg bg-muted px-3 py-2 text-sm">{w.message.text}</p>
    <span class="text-xs text-muted-foreground">Sent {dateTime(w.message.at, { now })}</span>
  {/if}
{/snippet}

{#snippet answer()}
  {#if w.answer}
    <p class="w-fit max-w-prose rounded-lg bg-primary/15 px-3 py-2 text-sm">{w.answer.text}</p>
    <span class="text-xs text-muted-foreground">{dateTime(w.answer.at, { now })}</span>
  {:else}
    <span class="text-sm text-muted-foreground">No answer yet</span>
  {/if}
{/snippet}

<div class="grid gap-6">
  <div class="grid gap-3">
    <SectionLabel level={3}>Blocks</SectionLabel>
    <ol class="grid gap-2">
      {@render block(1, 'Trigger', true, trigger)}
      {@render block(2, 'Gate', true, gate)}
      {@render block(3, 'What the turn was shown', !!w.shown, shown)}
      {@render block(4, 'Decision', !!w.decision, decision)}
      {@render block(5, 'Message', !!w.message, message)}
      {@render block(6, 'Answer', !!w.message, answer)}
    </ol>
  </div>
  <OwnerNoteBox note={w.note} onsave={onnote} />
</div>
