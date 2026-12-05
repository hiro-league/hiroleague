<script lang="ts">
  // mockup: one reminder as a calm line, as Things lists them: a tick box that marks it done (or open again), the
  // title, small tags for what it has (a repeat, early alerts, a person, a place, Hiro's idea, a plain one, a strong
  // one), and its date at the right. A click on the line opens it in the side panel.
  //
  // Built from: shadcn-svelte's Checkbox and Lucide's icons. New: the line (closest: a shadcn Table row, which lays out
  // columns, not one line).
  import { ChevronsUp, CirclePause, BellRing, Lightbulb, MapPin, Repeat, User } from '@lucide/svelte';
  import { Checkbox } from '$kit/components/ui/checkbox/index.js';
  import { cn } from '$lib/utils';
  import { earlyText, lineDate, repeatText, ymdOf, type Reminder, type SectionKey } from './reminders-model';

  interface Props {
    reminder: Reminder;
    section: SectionKey;
    now: number;
    onopen: (reminder: Reminder) => void;
    ondone: (reminder: Reminder, done: boolean) => void;
    /** Just ticked or unticked: shown in its new state here, before it moves. */
    settling?: boolean;
  }
  let { reminder: r, section, now, onopen, ondone, settling = false }: Props = $props();

  const date = $derived(lineDate(r, section, now));
  /** Ticked as it shows now: a line just ticked shows ticked before it moves. */
  const ticked = $derived((r.standing === 'done') !== settling);
  const closed = $derived(ticked || r.standing === 'dropped');
  const overdue = $derived(section === 'today' && !!r.date && r.date < ymdOf(new Date(now)));
</script>

<div class={cn('flex items-center gap-3 px-3 transition-colors duration-300 hover:bg-accent/40', settling && 'bg-success/10')}>
  {#if r.standing === 'paused'}
    <span title="Paused" class="grid size-4 shrink-0 place-items-center"><CirclePause class="size-4 text-muted-foreground" /></span>
  {:else}
    <Checkbox
      checked={ticked}
      disabled={r.standing === 'dropped'}
      onCheckedChange={() => ondone(r, r.standing !== 'done')}
      aria-label={ticked ? `Open "${r.title}" again` : `Mark "${r.title}" done`}
      title={r.standing === 'dropped' ? 'Dropped' : ticked ? 'Open it again' : 'Mark done'}
    />
  {/if}

  <button type="button" class="flex min-w-0 flex-1 items-center gap-3 py-2 text-left" onclick={() => onopen(r)}>
    <span class="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-0.5">
      <span class={cn('text-sm transition-colors duration-300', closed && 'text-muted-foreground line-through decoration-muted-foreground/50')}>{r.title}</span>
      <span class="flex flex-wrap items-center gap-x-2.5 text-xs text-muted-foreground">
        {#if r.weight === 'strong'}<span title="Importance: strong"><ChevronsUp class="size-3.5 text-warning" /></span>{/if}
        {#if r.repeat}<span title={repeatText(r.repeat, now)}><Repeat class="size-3.5" /></span>{/if}
        {#if r.early.length}<span title={earlyText(r.early)}><BellRing class="size-3.5" /></span>{/if}
        {#if r.person}<span class="flex items-center gap-1"><User class="size-3.5" />{r.person}</span>{/if}
        {#if r.place}<span class="flex items-center gap-1"><MapPin class="size-3.5" />{r.place}</span>{/if}
        {#if r.keptBy === 'hiro'}<span class="flex items-center gap-1 text-primary"><Lightbulb class="size-3.5" />Hiro's idea</span>{/if}
        {#if !r.followsUp}<span class="rounded border px-1 text-[11px]" title="Hiro does not follow up: sent in plain words at the set times">Plain</span>{/if}
      </span>
    </span>

    {#if date}
      <span class={cn('shrink-0 text-xs tabular-nums text-muted-foreground', overdue && 'text-warning')}>{date}</span>
    {/if}
  </button>
</div>
