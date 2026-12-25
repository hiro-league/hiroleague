<script lang="ts">
  // Hiro is writing a reply: the three dots, and beside them a line while Hiro asks again after an answer came back
  // empty (the reply speed's fix list, 15). The line is no message: it goes when the reply lands.
  import { fly } from 'svelte/transition';

  type Props = { tryingAgain?: boolean };
  let { tryingAgain = false }: Props = $props();
</script>

<div class="flex w-full flex-wrap items-center justify-start gap-2.5" in:fly={{ y: 8, duration: 160 }} aria-label="Agent is typing">
  <div
    class="flex items-center gap-1.5 rounded-2xl border border-border bg-secondary px-4 py-3 text-secondary-foreground shadow-sm dark:border-border dark:bg-secondary/40 dark:text-foreground dark:ring-1 dark:ring-border/80"
  >
    <span class="size-1.5 animate-bounce rounded-full bg-current opacity-55"></span>
    <span class="size-1.5 animate-bounce rounded-full bg-current opacity-70 [animation-delay:120ms]"></span>
    <span class="size-1.5 animate-bounce rounded-full bg-current opacity-85 [animation-delay:240ms]"></span>
  </div>
  {#if tryingAgain}
    <span role="status" class="font-sans text-xs text-muted-foreground">Hiro is having trouble answering, trying again</span>
  {/if}
</div>
