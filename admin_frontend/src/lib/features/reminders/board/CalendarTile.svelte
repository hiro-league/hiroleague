<script lang="ts">
  // A day as the page of a calendar: its month, its number, its weekday. The one way this page draws a date in a list.
  // New: the closest is shadcn-svelte's Calendar, a whole month to pick from.
  import type { Snippet } from 'svelte';
  import { Check, X } from '@lucide/svelte';
  import { shortDate, weekday } from '$kit/format/time';
  import { cn } from '$lib/utils';

  type Props = { date: Date; small?: boolean; /** What became of it, over its month. */ mark?: 'done' | 'missed' | null; /** Today's page: its month stands out. */ today?: boolean; class?: string; /** Along its bottom. */ children?: Snippet };
  let { date, small = false, mark = null, today = false, class: cls = '', children }: Props = $props();
</script>

<span
  class={cn(
    'block shrink-0 overflow-hidden rounded-lg border text-center transition-colors',
    small ? 'w-12' : 'w-14',
    mark === 'done' && 'border-success/60',
    mark === 'missed' && 'text-muted-foreground opacity-70',
    cls
  )}
>
  <span
    class={cn(
      'flex h-5 items-center justify-center gap-0.5 text-[10px] font-semibold uppercase transition-colors',
      mark === 'done' ? 'bg-success text-background' : mark === 'missed' ? 'bg-foreground/15' : today ? 'bg-primary text-primary-foreground' : 'bg-primary/15 text-primary'
    )}
  >
    {#if mark === 'done'}<Check class="size-3 stroke-3" />{:else if mark === 'missed'}<X class="size-3" />{/if}{shortDate(date, false, date).split(' ')[0]}
  </span>
  <span class={cn('block pt-0.5 leading-tight font-bold tabular-nums', small ? 'text-lg' : 'text-xl', mark === 'missed' && 'line-through')}>{date.getDate()}</span>
  <span class="block pb-1 text-[10px] text-muted-foreground">{weekday(date)}</span>
  {@render children?.()}
</span>
