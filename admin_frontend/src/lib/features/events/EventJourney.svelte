<script lang="ts">
  // One event's journey, in the side panel: its facts (the event's shape in the design), what the gate judged each
  // time (every rule in order and its answer, and until when it waits), and each part it went through, with what that
  // part took in and gave out, how long it took and the AI it used. Its story links to the Logs page.
  //
  // Built from: the UI kit's SectionLabel; shadcn-svelte's Badge and Table; the admin's DetailFieldGrid.
  import { ExternalLink } from '@lucide/svelte';
  import * as Table from '$kit/components/ui/table/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import { clock, dateTime } from '$kit/format/time';
  import DetailFieldGrid from '$lib/components/page/DetailFieldGrid.svelte';
  import { cn } from '$lib/utils';
  import { CHOSEN_LABEL, PART_NAME, partName, storyLink, type HubEvent, type RuleCheck } from './events-model';

  let { e, now }: { e: HubEvent; now: number } = $props();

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

<div class="grid gap-6">
  <div class="grid gap-3">
    <DetailFieldGrid rows={facts} />
    {#if e.storyId}
      <a href={storyLink(e.storyId)} class="flex w-fit items-center gap-1.5 text-xs text-primary hover:underline">
        <ExternalLink class="size-3.5" />Its story in Logs
      </a>
    {/if}
  </div>

  <div class="grid gap-3">
    <SectionLabel level={3}>At the gate</SectionLabel>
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
  </div>

  <div class="grid gap-3">
    <SectionLabel level={3}>Through the parts</SectionLabel>
    <ol class="grid gap-2">
      {#each e.steps as s, i (i)}
        <li class="grid gap-2 rounded-md border px-3 py-2.5">
          <div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
            <span class="grid size-5 place-items-center rounded-full bg-primary text-[11px] font-semibold text-primary-foreground tabular-nums">{i + 1}</span>
            <span class="font-medium">{partName(s.part)}</span>
            <span class="tabular-nums text-muted-foreground">{clock(s.at)}</span>
            {#if s.took}<span class="text-xs text-muted-foreground">took {s.took}</span>{/if}
            {#if s.ai}<span class="text-xs text-muted-foreground">AI: {s.ai}</span>{/if}
          </div>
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
        </li>
      {/each}
    </ol>
  </div>
</div>
