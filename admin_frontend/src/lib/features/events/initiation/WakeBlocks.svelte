<script lang="ts">
  // mockup
  // One wake, in the side panel: its blocks in order (the trigger, the gate's answer, what the turn was shown, Hiro's
  // decision, the message, the answer), then the owner's note. A block the wake never reached is dashed. A click on a
  // block's name or its chevron collapses it, and it stays collapsed from one wake to the next. What the turn was
  // shown is in sections, each under its header.
  //
  // Built from: the UI kit's SectionLabel; shadcn-svelte's Table and Badge; Lucide's chevron; the admin's
  // DetailFieldGrid; this folder's OwnerNoteBox. The numbered blocks follow EventJourney's "Through the parts".
  import type { Snippet } from 'svelte';
  import { ChevronDown } from '@lucide/svelte';
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import { dateTime } from '$kit/format/time';
  import DetailFieldGrid from '$lib/components/page/DetailFieldGrid.svelte';
  import { cn } from '$lib/utils';
  import { personName } from '$lib/features/hiro-knows/hiro-knows-mock';
  import OwnerNoteBox from './OwnerNoteBox.svelte';
  import { GROUP_BODY, GROUP_HEAD } from './panel-class';
  import type { OwnerNote, Wake } from './initiation-mock';

  interface Props {
    w: Wake;
    now: number;
    onnote: (n: OwnerNote) => void;
    /** The blocks the owner collapsed, by block. */
    collapsed: Record<string, boolean>;
    ontoggle: (block: string) => void;
  }
  let { w, now, onnote, collapsed, ontoggle }: Props = $props();
</script>

{#snippet block(n: number, id: string, title: string, reached: boolean, body: Snippet)}
  {@const closed = !!collapsed[id]}
  <li class={cn('grid gap-2 rounded-md border px-3 py-2.5', !reached && 'border-dashed text-muted-foreground')}>
    {#snippet head()}
      <span
        class={cn(
          'grid size-5 place-items-center rounded-full text-[11px] font-semibold tabular-nums',
          reached ? 'bg-primary text-primary-foreground' : 'border border-dashed'
        )}>{n}</span
      >
      <span class="font-medium">{title}</span>
    {/snippet}
    {#if reached}
      <button
        type="button"
        class="-mx-1 flex items-center gap-3 rounded px-1 text-left text-sm hover:bg-accent/40"
        aria-expanded={!closed}
        aria-controls="wake-block-{id}"
        onclick={() => ontoggle(id)}
      >
        {@render head()}
        <ChevronDown class={cn('ml-auto size-4 text-muted-foreground transition-transform', closed && '-rotate-90')} aria-hidden="true" />
      </button>
    {:else}
      <div class="flex items-center gap-3 text-sm">
        {@render head()}
        <span class="text-xs">Not reached</span>
      </div>
    {/if}
    {#if reached}<div id="wake-block-{id}" class="grid gap-2" hidden={closed}>{@render body()}</div>{/if}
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
    <div class="grid gap-5">
      <section class="grid gap-1.5">
        <h4 class={GROUP_HEAD}>Now</h4>
        <div class={GROUP_BODY}>
          <DetailFieldGrid
            rows={[
              [
                { label: 'Date and hour', value: `${dateTime(w.at, { now })} · ${s.when}` },
                { label: 'Silence', value: s.silence }
              ]
            ]}
          />
        </div>
      </section>
      <div class="grid gap-5 sm:grid-cols-2">
        <section class="grid content-start gap-1.5">
          <h4 class={GROUP_HEAD}>About you</h4>
          <div class={GROUP_BODY}>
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
        </section>
        <div class="grid content-start gap-5">
          <section class="grid gap-1.5">
            <h4 class={GROUP_HEAD}>Short-term</h4>
            <ul class={cn(GROUP_BODY, 'list-disc gap-0 pl-7 text-sm text-muted-foreground')}>
              {#each s.mind as m (m)}<li>{m}</li>{:else}<li class="list-none">Nothing</li>{/each}
            </ul>
          </section>
          <section class="grid gap-1.5">
            <h4 class={GROUP_HEAD}>Skills</h4>
            <div class={GROUP_BODY}>
              {#each s.skills as k (k.name)}
                <p class="text-sm"><span class="font-medium">{k.name}</span> <span class="text-muted-foreground">· {k.status}</span></p>
              {/each}
            </div>
          </section>
          <section class="grid gap-1.5">
            <h4 class={GROUP_HEAD}>Last starts</h4>
            <div class={GROUP_BODY}>
              {#each s.starts as t (t.when)}
                <p class="text-sm">{t.when}: "{t.text}" <span class="text-muted-foreground">· {t.received}</span></p>
              {:else}
                <span class="text-sm text-muted-foreground">None</span>
              {/each}
            </div>
          </section>
        </div>
      </div>
      <section class="grid gap-1.5">
        <h4 class={GROUP_HEAD}>Last messages</h4>
        <ol class={GROUP_BODY}>
          {#each s.recent as x, i (i)}
            <li class="grid grid-cols-[9rem_4rem_1fr] gap-3 text-sm">
              <span class="tabular-nums text-muted-foreground">{dateTime(x.at, { now })}</span>
              <span class="font-medium">{x.who}</span>
              <span class="text-muted-foreground">{x.text}</span>
            </li>
          {/each}
        </ol>
      </section>
      <section class="grid gap-1.5">
        <h4 class={GROUP_HEAD}>Hiro's reaching-out prompt</h4>
        <div class={GROUP_BODY}>
          <pre class="rounded-md border bg-muted/30 px-3 py-2.5 font-mono text-xs leading-relaxed whitespace-pre-wrap">{s.way}</pre>
        </div>
      </section>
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
    {@const m = w.message}
    <p class="w-fit max-w-prose rounded-lg bg-muted px-3 py-2 text-sm">{m.text}</p>
    {#if m.held}
      <span class="text-xs text-muted-foreground">Written {dateTime(m.at, { now })}</span>
      <p class="text-sm text-warning">Held at the gate until {dateTime(m.held.until, { now })} · {m.held.rule}: {m.held.why}</p>
    {/if}
    {#if m.sentAt}<span class="text-xs text-muted-foreground">Sent {dateTime(m.sentAt, { now })}</span>{/if}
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
      {@render block(1, 'trigger', 'Trigger', true, trigger)}
      {@render block(2, 'gate', 'Gate', true, gate)}
      {@render block(3, 'shown', 'What the turn was shown', !!w.shown, shown)}
      {@render block(4, 'decision', 'Decision', !!w.decision, decision)}
      {@render block(5, 'message', 'Message', !!w.message, message)}
      {@render block(6, 'answer', 'Answer', !!w.message?.sentAt, answer)}
    </ol>
  </div>
  <OwnerNoteBox note={w.note} onsave={onnote} />
</div>
