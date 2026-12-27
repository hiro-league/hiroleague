<script lang="ts">
  // What Hiro felt and did with a message, on one line (Hiro Row 1 - Body): the feeling with its strength, then the
  // sign and the action, each in its own colour; what each is shows on hover. The plate carries the page's background,
  // so the colours read on the person's bubble too. The words are felt-lines.ts'.
  import { cn } from '$lib/utils';
  import { CAT } from '$kit/ui/category';
  import type { FeltLine, FeltPart } from './felt-lines';

  type Props = { lines: FeltLine[] };
  let { lines }: Props = $props();

  const COLOUR: Record<FeltPart, string> = { feeling: CAT.text[1], strip: CAT.text[8], action: CAT.text[3] };
</script>

{#each lines as line (line.key)}
  <span
    class={cn('rounded-md bg-background/85 px-1.5 py-0.5 font-sans text-[11px] leading-snug font-semibold', COLOUR[line.key])}
    title={line.title}
  >
    {line.value}{#if line.strength}&nbsp;<span class="tabular-nums">{line.strength}</span>{/if}
  </span>
{/each}
