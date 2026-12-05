<script lang="ts">
  // mockup (Hiro Row 1 - Mind A): a message Hiro started, as the conversation shows it: Hiro's bubble with a line on
  // top saying Hiro started it and why (a due reminder, a reminder check-in). Drawn after the thread from mock data.
  //
  // Built from: the same bubble as ChatMessageBubble; Lucide's icon; the UI kit's MockupBadge.
  import { BellRing } from '@lucide/svelte';
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
</script>

<div class="flex w-full justify-start">
  <div
    class="grid max-w-[85%] gap-1.5 rounded-2xl border border-border bg-secondary px-4 py-2.5 text-secondary-foreground shadow-sm dark:bg-secondary/40 dark:text-foreground dark:ring-1 dark:ring-border/80"
  >
    <div class="flex flex-wrap items-center gap-1.5 text-xs text-primary">
      <BellRing class="size-3.5" />
      <span class="font-medium">Started by Hiro</span>
      <span class="text-muted-foreground">· Due reminder: Call the bank when they open</span>
      <MockupBadge />
    </div>
    <p class="min-w-0 whitespace-pre-wrap break-words font-sans text-sm">
      The bank is open now. Want to call about the card before the morning fills up?
    </p>
    <span class="self-end font-sans text-[10px] leading-none tabular-nums opacity-40">Today, 9:30 AM</span>
  </div>
</div>
