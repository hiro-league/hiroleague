<script lang="ts">
  // One wake of the time trigger (Hiro Row 1 - Mind B), in the side panel: its blocks in order (the trigger, the gate's answer, what the turn was shown, Hiro's
  // decision, the message, the answer), then the owner's note, under the strip that jumps to a block. A block the
  // wake never reached is dashed. What the turn was shown is in sections, each under its header. A message that became
  // an event links to that event's journey; the wake's story links to the Logs page.
  //
  // Built from: shadcn-svelte's Table, Badge and Button; the admin's DetailFieldGrid; the Events page's JourneyStrip and
  // JourneyBlock; this folder's OwnerNoteBox.
  import * as Table from '$kit/components/ui/table/index.js';
  import { ExternalLink } from '@lucide/svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import { agoShort, dateTime } from '$kit/format/time';
  import DetailFieldGrid from '$lib/components/page/DetailFieldGrid.svelte';
  import { isFeatureActive } from '$lib/shell/features';
  import { cn } from '$lib/utils';
  import OwnerNoteBox from './OwnerNoteBox.svelte';
  import { GROUP_BODY, GROUP_HEAD } from '../panel-class';
  import JourneyBlock from '../JourneyBlock.svelte';
  import JourneyStrip from '../JourneyStrip.svelte';
  import type { PanelSteps } from '../panel-steps.svelte';
  import type { FlowPath } from '../PathFlow.svelte';
  import { storyLink, type RuleCheck } from '../events-model';
  import type { OwnerNote, Wake } from './initiation-model';

  interface Props {
    w: Wake;
    now: number;
    onnote: (n: OwnerNote) => Promise<string>;
    steps: PanelSteps;
    /** Open the event the wake's message became. */
    onevent: (id: string) => void;
  }
  let { w, now, onnote, steps, onevent }: Props = $props();

  const may = $derived(w.gate?.verdict === 'pass');
  const ANSWER: Record<RuleCheck['answer'], { label: string; variant: 'secondary' | 'outline' | 'warning' | 'destructive' }> = {
    pass: { label: 'Pass', variant: 'secondary' },
    next: { label: 'Nothing to say', variant: 'outline' },
    wait: { label: 'Wait', variant: 'warning' },
    drop: { label: 'Drop', variant: 'destructive' }
  };

  const blocks = $derived([
    { id: 'wake-trigger', label: 'Trigger', reached: true, body: trigger },
    { id: 'wake-gate', label: 'Gate', reached: !!w.gate, body: gate },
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
        { label: 'Person', value: w.person }
      ],
      [
        ...(isFeatureActive('characters') ? [{ label: 'Character', value: w.character || 'Hiro' }] : []),
        { label: 'Frequency', value: w.frequency }
      ]
    ]}
  />
{/snippet}

{#snippet gate()}
  {#if w.gate}
    <p class={cn('text-sm', !may && 'text-warning')}>
      {may ? 'Hiro may start a conversation now' : `Nothing Hiro starts would pass until ${w.gate.until ? dateTime(w.gate.until, { now }) : 'later'}; no AI call was made`}
    </p>
    <Table.Root>
      <Table.Body>
        {#each w.gate.checks as c, i (i)}
          <Table.Row>
            <Table.Cell class="w-64 py-1.5">{c.rule}</Table.Cell>
            <Table.Cell class="w-32 py-1.5"><Badge variant={ANSWER[c.answer].variant}>{ANSWER[c.answer].label}</Badge></Table.Cell>
            <Table.Cell class="py-1.5 whitespace-normal text-muted-foreground">{c.why}</Table.Cell>
          </Table.Row>
        {/each}
      </Table.Body>
    </Table.Root>
  {/if}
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
                { label: 'Date and hour', value: dateTime(w.at, { now }) },
                { label: 'Last talked', value: s.lastTalked ? `${dateTime(s.lastTalked, { now })} · ${agoShort(s.lastTalked, w.at)} before` : 'Never' }
              ]
            ]}
          />
        </div>
      </section>
      <div class="grid gap-5 sm:grid-cols-2">
        <section class="grid content-start gap-1.5">
          <h4 class={GROUP_HEAD}>User data</h4>
          <div class={GROUP_BODY}>
            {#each s.about as g, gi (gi)}
              <div class="text-sm">
                <span class="font-medium">{g.group}</span>
                <ul class="list-disc pl-5 text-muted-foreground">
                  {#each g.facts as f, i (i)}<li>{f}</li>{/each}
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
              {#each s.mind as m, i (i)}<li>{m}</li>{:else}<li class="list-none">Nothing</li>{/each}
            </ul>
          </section>
          <section class="grid gap-1.5">
            <h4 class={GROUP_HEAD}>Skills</h4>
            <div class={GROUP_BODY}>
              {#each s.skills as k, i (i)}
                <p class="text-sm">{k.replace(/^- /, '')}</p>
              {:else}
                <span class="text-sm text-muted-foreground">None</span>
              {/each}
            </div>
          </section>
          <section class="grid gap-1.5">
            <h4 class={GROUP_HEAD}>Last starts</h4>
            <div class={GROUP_BODY}>
              {#each s.starts as t, i (i)}
                <p class="text-sm">{dateTime(t.at, { now })}: "{t.text}" <span class="text-muted-foreground">{t.intent ? `· To: ${t.intent} ` : ''}· {t.answered ? 'Answered' : 'No answer'}</span></p>
              {:else}
                <span class="text-sm text-muted-foreground">None</span>
              {/each}
            </div>
          </section>
        </div>
      </div>
      {#if s.reachingOut}
        <section class="grid gap-1.5">
          <h4 class={GROUP_HEAD}>How {w.character || 'the character'} reaches out</h4>
          <p class={cn(GROUP_BODY, 'whitespace-pre-wrap text-sm text-muted-foreground')}>{s.reachingOut}</p>
        </section>
      {/if}
      <section class="grid gap-1.5">
        <h4 class={GROUP_HEAD}>Last messages</h4>
        <ol class={GROUP_BODY}>
          {#each s.recent as x, i (i)}
            <li class="grid grid-cols-[9rem_4rem_1fr] gap-3 text-sm">
              <span class="tabular-nums text-muted-foreground">{dateTime(x.at, { now })}</span>
              <span class="font-medium">{x.who}</span>
              <span class="text-muted-foreground">{x.text}</span>
            </li>
          {:else}
            <li class="text-sm text-muted-foreground">None</li>
          {/each}
        </ol>
      </section>
    </div>
  {/if}
{/snippet}

{#snippet decision()}
  {#if w.decision}
    {@const d = w.decision}
    <div class="flex flex-wrap items-center gap-2 text-sm">
      <Badge variant={d.speak ? 'default' : 'outline'}>{d.speak ? 'Speak' : 'Stay quiet'}</Badge>
      <span class="text-xs text-muted-foreground">took {w.took}{w.ai ? ` · AI: ${w.ai}` : ''}</span>
    </div>
    {#if d.speak}
      <DetailFieldGrid
        rows={[
          { label: 'Skill', value: d.skill || 'None' },
          { label: 'Intent', value: d.intent, wrap: true },
          { label: 'Why now', value: d.whyNow, wrap: true }
        ]}
      />
    {:else}
      <DetailFieldGrid rows={[{ label: 'Reason', value: d.silenceReason, wrap: true }]} />
    {/if}
  {/if}
{/snippet}

{#snippet message()}
  {#if w.message}
    {@const m = w.message}
    <p class="w-fit max-w-prose rounded-lg bg-muted px-3 py-2 text-sm">{m.text}</p>
    {#if m.held}
      <span class="text-xs text-muted-foreground">Written {dateTime(m.at, { now })}</span>
      <p class="text-sm text-warning">Held at the gate{m.held.until ? ` until ${dateTime(m.held.until, { now })}` : ''} · {m.held.rule}: {m.held.why}</p>
    {/if}
    {#if m.sentAt}<span class="text-xs text-muted-foreground">Sent {dateTime(m.sentAt, { now })}</span>{/if}
    {#if !m.sentAt && !m.held}<span class="text-sm text-muted-foreground">{w.words}</span>{/if}
    {#if m.eventId}
      <Button variant="link" size="sm" class="h-auto w-fit p-0" onclick={() => onevent(m.eventId)}>Its journey as an event</Button>
    {/if}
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
  {#if !w.shown && w.ended !== 'held'}<p class="text-sm text-muted-foreground">{w.words}</p>{/if}
  {#if w.storyId}
    <a class="inline-flex w-fit items-center gap-1 text-sm text-primary hover:underline" href={storyLink(w.storyId)}>
      Its story in the logs <ExternalLink class="size-3.5" aria-hidden="true" />
    </a>
  {/if}
  <OwnerNoteBox note={w.note} onsave={onnote} />
</div>
