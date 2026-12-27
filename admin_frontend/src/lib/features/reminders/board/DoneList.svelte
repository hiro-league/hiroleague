<script lang="ts">
  // Everything done, each time on its own (a repeating one's too), under its day, the latest first; what was let go is
  // there struck through. Built from: the kit's Panel and SectionLabel, shadcn-svelte's Button.
  import { Check, X } from '@lucide/svelte';
  import { slide } from 'svelte/transition';
  import { Button } from '$kit/components/ui/button/index.js';
  import { clock, day, dayOf } from '$kit/format/time';
  import Panel from '$kit/ui/panel.svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import { cn } from '$lib/utils';
  import type { RemindersBoard } from './board.svelte';
  import { byDay } from './times';

  let { b }: { b: RemindersBoard } = $props();

  const SHORT = 6;
  let all = $state(false);
  const done = $derived(b.closed.filter((t) => t.state === 'done').length);
  const days = $derived(byDay(all ? b.closed : b.closed.slice(0, SHORT)));
</script>

<Panel title="Done · {done}" contentClass="grid grid-cols-1 gap-3">
  {#each days as d (d.ymd)}
    <div class="grid grid-cols-1 gap-1" transition:slide={{ duration: 200 }}>
      <SectionLabel level={3}>{day(dayOf(d.ymd), b.now)}</SectionLabel>
      <ul class="grid grid-cols-1 gap-0.5">
        {#each d.times as t (t.key)}
          <li transition:slide={{ duration: 200 }}>
            <button type="button" class="flex h-8 w-full items-center gap-2 rounded-md px-1 text-left hover:bg-accent/50" onclick={() => b.open(t.reminder)}>
              <span class={cn('grid size-5 shrink-0 place-items-center rounded-full', t.state === 'done' ? 'bg-success/15 text-success' : 'bg-foreground/10 text-muted-foreground')}>
                {#if t.state === 'done'}<Check class="size-3 stroke-3" />{:else}<X class="size-3" />{/if}
              </span>
              <span class={cn('min-w-0 flex-1 truncate text-sm', t.state === 'missed' && 'text-muted-foreground line-through')} title={t.reminder.title}>{t.reminder.title}</span>
              {#if !t.allDay}<span class="shrink-0 text-xs text-muted-foreground tabular-nums">{clock(t.at)}</span>{/if}
            </button>
          </li>
        {/each}
      </ul>
    </div>
  {/each}
  {#if b.closed.length > SHORT}
    <Button variant="ghost" size="sm" class="justify-self-start" onclick={() => (all = !all)}>{all ? 'Show less' : `Show all ${b.closed.length}`}</Button>
  {/if}
</Panel>
