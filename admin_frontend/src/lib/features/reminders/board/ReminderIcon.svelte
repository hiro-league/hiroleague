<script lang="ts">
  // A reminder's emoji on its tile. New: closest is the kit's StatTile, whose icon only comes with its tile.
  import { cn } from '$lib/utils';
  import { NO_EMOJI } from './look';

  let { emoji, class: cls = '' }: { emoji: string; class?: string } = $props();
</script>

<span class={cn('grid size-10 shrink-0 place-items-center rounded-xl bg-foreground/7 text-lg leading-none', cls)} aria-hidden="true">{emoji || NO_EMOJI}</span>
