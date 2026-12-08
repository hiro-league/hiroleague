<script lang="ts">
  // One event's journey, in the side panel: its facts (the event's shape in the design), what the gate judged each
  // time (every rule in order and its answer, and until when it waits), and each part it went through, with what that
  // part took in and gave out, how long it took and the AI it used. Its story links to the Logs page. Each is a block
  // that collapses, under the strip that jumps to one.
  //
  // Built from: shadcn-svelte's Badge and Table; the admin's DetailFieldGrid; this folder's JourneyStrip and
  // JourneyBlock.
  import { ExternalLink } from '@lucide/svelte';
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { clock, dateTime } from '$kit/format/time';
  import DetailFieldGrid from '$lib/components/page/DetailFieldGrid.svelte';
  import { cn } from '$lib/utils';
  import { CHOSEN_LABEL, PART_NAME, partName, storyLink, type HubEvent, type RuleCheck } from './events-model';

  import JourneyBlock from './JourneyBlock.svelte';
  import JourneyStrip from './JourneyStrip.svelte';
  import type { PanelSteps } from './panel-steps.svelte';

  import type { FlowBox, FlowPath } from './PathFlow.svelte';
  // mockup: the initiation system's parts, as a mock event names them
  import { FLOW_PART_NAME } from './initiation/one-flow-mock';

  /** extras: the flow also draws the people's messages and the initiation system's parts (mockup). */
  let { e, now, steps, extras = false }: { e: HubEvent; now: number; steps: PanelSteps; extras?: boolean } = $props();

  const BOX: Record<string, FlowBox> = {
    scheduler: 'scheduler',
    reminders: 'reminders',
    hub: 'hub',
    gate: 'gate',
    turn: 'turn',
    delivery: 'delivery',
    [FLOW_PART_NAME.trigger]: 'trigger',
    [FLOW_PART_NAME.initiation]: 'initiation'
  };

  /** A part's block: its place in the panel, and the step it collapses with (the same part in every event). */
  const parts = $derived(e.steps.map((s, i) => ({ s, n: i + 3, id: `event-part-${i}`, key: `event-part-${s.part}` })));
  /** The event's path through the flow: each part it went through jumps to its block; the gate to its rules too. */
  const path = $derived.by(() => {
    const out: FlowPath = {};
    if (e.kind === 'person_message') out.messages = [{ id: 'event-facts', n: 1, label: 'Event' }];
    for (const p of parts) {
      const box = BOX[p.s.part];
      if (box) (out[box] ??= []).push({ id: p.id, n: p.n, label: `${partName(p.s.part)}, ${clock(p.s.at)}` });
    }
    if (out.gate) out.gate = [{ id: 'event-gate', n: 2, label: 'At the gate' }, ...out.gate];
    return out;
  });
  /** A jump opens the block: a part's by the step it collapses with. */
  const openBlock = (id: string) => steps.open(parts.find((p) => p.id === id)?.key ?? id);

  const ANSWER: Record<RuleCheck['answer'], { label: string; variant: 'secondary' | 'outline' | 'warning' | 'destructive' }> = {
    pass: { label: 'Pass', variant: 'secondary' },
    next: { label: 'Nothing to say', variant: 'outline' },
    wait: { label: 'Wait', variant: 'warning' },
    drop: { label: 'Drop', variant: 'destructive' }
  };
  const VERDICT_TEXT = { pass: 'Passed', wait: 'Waits', drop: 'Dropped' } as const;
  const PRESSING: Record<string, string> = { weak: 'Weak', medium: 'Medium', strong: 'Strong' };

  const facts = $derived([
    [
      { label: 'Kind', value: e.kindLabel },
      { label: 'For', value: e.forWhom }
    ],
    [
      { label: 'Moment chosen by', value: CHOSEN_LABEL[e.chosenBy] },
      { label: 'How pressing', value: PRESSING[e.pressing] ?? (e.pressing || 'Not said') }
    ],
    [
      { label: 'Worded by the character', value: e.wantsWording ? 'Yes' : 'No' },
      { label: 'Went to', value: e.route ? PART_NAME[e.route] : 'Nowhere yet' }
    ]
  ]);
</script>

<JourneyStrip {path} {extras} onjump={openBlock} />
<ol class="grid gap-2">
  <JourneyBlock id="event-facts" n={1} title="Event" closed={!!steps.collapsed['event-facts']} ontoggle={() => steps.toggle('event-facts')}>
    <DetailFieldGrid rows={facts} />
    {#if e.storyId}
      <a href={storyLink(e.storyId)} class="flex w-fit items-center gap-1.5 text-xs text-primary hover:underline">
        <ExternalLink class="size-3.5" />Its story in Logs
      </a>
    {/if}
  </JourneyBlock>
  <JourneyBlock id="event-gate" n={2} title="At the gate" closed={!!steps.collapsed['event-gate']} ontoggle={() => steps.toggle('event-gate')}>
    {#each e.judgements as j, i (i)}
      <div class="grid gap-2 rounded-md border px-3 py-2.5">
        <div class="flex flex-wrap items-center gap-2 text-sm">
          <span class="tabular-nums text-muted-foreground">{dateTime(j.at, { now })}</span>
          <span class="font-medium">{i === 0 ? 'On arrival' : 'Review'}</span>
          <span>·</span>
          <span class={cn(j.verdict === 'wait' && 'text-warning', j.verdict === 'drop' && 'text-destructive')}>
            {VERDICT_TEXT[j.verdict]}{j.until ? ` until ${dateTime(j.until, { now })}` : ''}
          </span>
        </div>
        <Table.Root>
          <Table.Body>
            {#each j.checks as c (c.rule)}
              <Table.Row>
                <Table.Cell class="w-64 py-1.5">{c.rule}</Table.Cell>
                <Table.Cell class="w-24 py-1.5"><Badge variant={ANSWER[c.answer].variant}>{ANSWER[c.answer].label}</Badge></Table.Cell>
                <Table.Cell class="py-1.5 whitespace-normal text-muted-foreground">{c.why}</Table.Cell>
              </Table.Row>
            {/each}
          </Table.Body>
        </Table.Root>
      </div>
    {/each}
  </JourneyBlock>

  {#each parts as p (p.id)}
    {@const s = p.s}
    <JourneyBlock id={p.id} n={p.n} title={partName(s.part)} closed={!!steps.collapsed[p.key]} ontoggle={() => steps.toggle(p.key)}>
      {#snippet meta()}
        <span class="tabular-nums text-muted-foreground">{clock(s.at)}</span>
        {#if s.took}<span class="text-xs text-muted-foreground">took {s.took}</span>{/if}
        {#if s.ai}<span class="text-xs text-muted-foreground">AI: {s.ai}</span>{/if}
      {/snippet}
      <div class="grid gap-3 sm:grid-cols-2">
        <div class="grid content-start gap-1">
          <span class="text-xs font-medium text-muted-foreground">Took in</span>
          <DetailFieldGrid rows={s.tookIn.map((f) => ({ ...f, wrap: true }))} />
        </div>
        <div class="grid content-start gap-1">
          <span class="text-xs font-medium text-muted-foreground">Gave out</span>
          <DetailFieldGrid rows={s.gaveOut.map((f) => ({ ...f, wrap: true }))} />
        </div>
      </div>
    </JourneyBlock>
  {/each}
</ol>
