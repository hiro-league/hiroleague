<script lang="ts">
  // The message another one replies to: whose it is and its first words, on two lines at most, on the side its words
  // read from. Over a bubble's own words, and over the message box while a reply is written.
  import type { ReplyTo } from '$lib/api/chat-channels';
  import { textDirection } from '$lib/features/chat-channels/messages/text-direction';
  import { cn } from '$lib/utils';

  type Props = {
    quote: ReplyTo;
    /** The person's name in this chat. */
    person: string;
    /** Goes to the message; none when it isn't in the conversation shown. */
    onpress?: () => void;
    /** Hiro's name in the accent colour; off on the person's own bubble, which is that colour. */
    accent?: boolean;
    class?: string;
  };
  let { quote, person, onpress, accent = true, class: cls = '' }: Props = $props();

  const who = $derived(quote.by === 'hiro' ? 'Hiro' : person);
  const look = $derived(
    cn('grid min-w-0 gap-0.5 rounded-md border-s-3 border-current/40 bg-current/8 px-2.5 py-1.5 text-start font-sans text-xs', cls)
  );
</script>

{#snippet inside()}
  <span class={cn('font-semibold', accent && 'text-primary')}>{who}</span>
  <span class="line-clamp-2 break-words opacity-80">{quote.words}</span>
{/snippet}

{#if onpress}
  <button
    type="button"
    dir={textDirection(quote.words) ?? 'ltr'}
    class={cn(look, 'cursor-pointer transition-colors hover:bg-current/15 focus-visible:outline-2 focus-visible:outline-current')}
    title="Go to this message"
    onclick={onpress}
  >
    {@render inside()}
  </button>
{:else}
  <div dir={textDirection(quote.words) ?? 'ltr'} class={look}>{@render inside()}</div>
{/if}
