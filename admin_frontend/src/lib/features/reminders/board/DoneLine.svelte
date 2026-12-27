<script lang="ts">
  // How much of a day is done, as a line that fills in green.
  // New: neither the kit nor shadcn-svelte's pieces in it has a progress line (closest: the kit's Slider, which is dragged).
  import { cn } from '$lib/utils';
  import type { Score } from './times';

  let { score, class: cls = '' }: { score: Score; class?: string } = $props();
</script>

<span class={cn('block h-1 overflow-hidden rounded-full bg-foreground/15', cls)} aria-hidden="true">
  <span class="block h-full rounded-full bg-success transition-[width] duration-500" style:width="{score.total ? (score.done / score.total) * 100 : 0}%"></span>
</span>
