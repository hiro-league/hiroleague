<script lang="ts">
  // A message's words: each paragraph, line and list in the direction it reads in, starting from that side. What stands
  // out inside a line (bold, a link) keeps its own order, so an English name inside Arabic never moves the words
  // around it. No HTML is drawn from the message: every piece is text (message-blocks.ts).
  // Built from: a new piece. The admin's MarkdownPreview came closest, but it has one direction for everything.
  import { cn } from '$lib/utils';
  import { messageBlocks, type Block, type Inline } from './message-blocks';

  type Props = {
    text: string;
    /** Hiro's words are markdown; a person's are shown as typed. */
    markdown: boolean;
    linkClass?: string;
  };
  let { text, markdown, linkClass = '' }: Props = $props();

  const blocks = $derived(messageBlocks(text, markdown));
</script>

{#snippet inline(parts: Inline[])}{#each parts as p, i (i)}{#if p.kind === 'text' && p.href}<a
        href={p.href}
        target="_blank"
        rel="noopener noreferrer"
        dir="ltr"
        class={cn('underline underline-offset-2', linkClass)}>{p.text}</a
      >{:else if p.kind === 'text'}{p.text}{:else if p.kind === 'code'}<code
        dir="auto"
        class="rounded bg-current/10 px-1 font-mono text-[0.9em]">{p.text}</code
      >{:else if p.kind === 'break'}<br />{:else if p.kind === 'link'}<a
        href={p.href}
        target="_blank"
        rel="noopener noreferrer"
        dir="auto"
        class={cn('underline underline-offset-2', linkClass)}>{@render inline(p.children)}</a
      >{:else if p.kind === 'strong'}<strong dir="auto" class="font-semibold">{@render inline(p.children)}</strong
      >{:else if p.kind === 'em'}<em dir="auto">{@render inline(p.children)}</em>{:else}<del dir="auto"
        >{@render inline(p.children)}</del
      >{/if}{/each}{/snippet}

{#snippet drawn(list: Block[], inItem: boolean)}
  {#each list as b, i (i)}
    {#if b.kind === 'text'}
      <div class={cn(b.heading && 'font-semibold')}>
        {#each b.lines as line, n (n)}
          <!-- In a list, a line of the other direction still starts beside its mark -->
          <p dir={line.dir} class={cn('whitespace-pre-wrap', inItem ? '[text-align:match-parent]' : 'text-start')}>{@render inline(line.inline)}</p>
        {/each}
      </div>
    {:else if b.kind === 'list'}
      <svelte:element
        this={b.ordered ? 'ol' : 'ul'}
        dir={b.dir}
        start={b.ordered ? b.start : undefined}
        class={cn('grid gap-1 ps-5 text-start marker:text-current/60', b.ordered ? 'list-decimal' : 'list-disc')}
      >
        {#each b.items as item, n (n)}
          <li><div class="grid gap-1">{@render drawn(item.blocks, true)}</div></li>
        {/each}
      </svelte:element>
    {:else if b.kind === 'quote'}
      <blockquote dir={b.dir} class="grid gap-2 border-s-2 border-current/30 ps-3 text-start opacity-85">
        {@render drawn(b.blocks, false)}
      </blockquote>
    {:else if b.kind === 'code'}
      <pre dir="ltr" class="overflow-x-auto rounded-md bg-current/10 p-2 text-start font-mono text-xs">{b.text}</pre>
    {:else}
      <hr class="border-current/20" />
    {/if}
  {/each}
{/snippet}

<div class="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-2 font-sans text-sm break-words">
  {@render drawn(blocks, false)}
</div>
