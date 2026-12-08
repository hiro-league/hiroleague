<script lang="ts">
  // mockup
  // One wake, in the side panel: its blocks in order (the trigger, the gate's answer, what the turn was shown, Hiro's
  // decision, the message, the answer), then the owner's note, under the strip that jumps to a block. A block the
  // wake never reached is dashed. What the turn was shown is in sections, each under its header.
  //
  // Built from: shadcn-svelte's Table and Badge; the admin's DetailFieldGrid; the Events page's JourneyStrip and
  // JourneyBlock; this folder's OwnerNoteBox.
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { dateTime } from '$kit/format/time';
  import DetailFieldGrid from '$lib/components/page/DetailFieldGrid.svelte';
  import { cn } from '$lib/utils';
  import { personName } from '$lib/features/hiro-knows/hiro-knows-mock';
  import OwnerNoteBox from './OwnerNoteBox.svelte';
  import { GROUP_BODY, GROUP_HEAD } from '../panel-class';
  import JourneyBlock from '../JourneyBlock.svelte';
  import JourneyStrip from '../JourneyStrip.svelte';
  import type { PanelSteps } from '../panel-steps.svelte';
  import type { FlowPath } from '../PathFlow.svelte';
  import type { OwnerNote, Wake } from './initiation-mock';

  interface Props {
    w: Wake;
    now: number;
    onnote: (n: OwnerNote) => void;
    steps: PanelSteps;
  }
  let { w, now, onnote, steps }: Props = $props();

  const blocks = $derived([
    { id: 'wake-trigger', label: 'Trigger', reached: true, body: trigger },
    { id: 'wake-gate', label: 'Gate', reached: true, body: gate },
    { id: 'wake-shown', label: 'What the turn was shown', reached: !!w.shown, body: shown },
    { id: 'wake-decision', label: 'Decision', reached: !!w.decision, body: decision },
    { id: 'wake-message', label: 'Message', reached: !!w.message, body: message },
    { id: 'wake-answer', label: 'Answer', reached: !!w.message?.sentAt, body: answer }
  ]);
  /** The wake's path through the flow, each part with the blocks it stands for. */
  const path = $derived.by((): FlowPath => ({
    scheduler: [{ id: 'wake-trigger', n: 1, label: 'Trigger' }],
    trigger: [{ id: 'wake-trigger', n: 1, label: 'Trigger' }],
    gate: [{ id: 'wake-gate', n: 2, label: 'Gate' }],
    ...(w.shown && {
      initiation: [
        { id: 'wake-shown', n: 3, label: 'What the turn was shown' },
        { id: 'wake-decision', n: 4, label: 'Decision' }
      ]
    }),
    ...(w.message && { hub: [{ id: 'wake-message', n: 5, label: 'Message' }] }),
    ...(w.message?.sentAt && { delivery: [{ id: 'wake-message', n: 5, label: 'Message' }] }),
    ...(w.answer && { messages: [{ id: 'wake-answer', n: 6, label: 'Answer' }] })
  }));
</script>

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

<JourneyStrip {path} extras onjump={steps.open} />
<div class="grid gap-6">
  <ol class="grid gap-2">
    {#each blocks as b, i (b.id)}
      <JourneyBlock id={b.id} n={i + 1} title={b.label} reached={b.reached} closed={!!steps.collapsed[b.id]} ontoggle={() => steps.toggle(b.id)}>
        {@render b.body()}
      </JourneyBlock>
    {/each}
  </ol>
  <OwnerNoteBox note={w.note} onsave={onnote} />
</div>
