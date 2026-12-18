<script lang="ts">
  // What Hiro felt and did with a message, in words, on one line with its token and cost stats (Hiro Row 1 - Body):
  // shown and hidden by the same button. Each part is a small plate of its own, its title in its own colour; the
  // plate carries the page's background, so the colours read on the person's bubble too. The words are felt-lines.ts'.
  import { cn } from '$lib/utils';
  import { CAT } from '$kit/ui/category';
  import type { FeltLine, FeltPart } from './felt-lines';

  type Props = { lines: FeltLine[] };
  let { lines }: Props = $props();

  const TITLE: Record<FeltPart, string> = { feeling: CAT.text[1], strip: CAT.text[8], action: CAT.text[3] };
</script>

{#each lines as line (line.key)}
  <span
    class="rounded-md bg-background/85 px-1.5 py-0.5 font-sans text-[11px] leading-snug text-foreground"
    title={line.title || undefined}
  >
    <span class={cn('font-semibold', TITLE[line.key])}>{line.label}</span>
    <span class={line.shown ? 'font-semibold' : 'text-muted-foreground'}>{line.value}</span>
    {#if line.detail}<span class="text-muted-foreground">{line.value === 'None' ? `(${line.detail})` : `· ${line.detail}`}</span>{/if}
  </span>
{/each}
