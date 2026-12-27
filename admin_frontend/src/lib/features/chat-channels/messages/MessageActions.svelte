<script lang="ts">
  // Reply and React, on a message's upper edge: while the message is hovered, one of them has the keyboard, or the
  // message is pressed on a touch screen. React opens a small row of emojis, with the picker at its end.
  // Built from: shadcn's Button and Popover, and the admin's EmojiPopover.
  import { Plus, Reply, SmilePlus } from '@lucide/svelte';
  import EmojiPopover from '$lib/components/emoji/EmojiPopover.svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import * as Popover from '$kit/components/ui/popover/index.js';
  import { emojiChoices, sameEmoji } from '$lib/features/chat-channels/messages/message-emojis';
  import { cn } from '$lib/utils';

  type Props = {
    /** The emoji the person gave it. */
    own?: string;
    onreply: () => void;
    /** An emoji pressed; the one already given is taken off. */
    onemoji: (emoji: string) => void;
    /** Shown without a pointer over the message: it was pressed on a touch screen. */
    shown?: boolean;
    class?: string;
  };
  let { own, onreply, onemoji, shown = false, class: cls = '' }: Props = $props();

  let open = $state(false);

  function pick(emoji: string) {
    open = false;
    onemoji(emoji);
  }
</script>

<!-- Unseen, it takes no press: on a touch screen the first one shows it -->
<div
  class={cn(
    'absolute top-0 z-10 flex -translate-y-3/4 items-center rounded-full border bg-popover p-0.5 text-popover-foreground shadow-sm transition-opacity',
    !(shown || open) &&
      'pointer-events-none opacity-0 group-hover/message:pointer-events-auto group-hover/message:opacity-100 has-[:focus-visible]:pointer-events-auto has-[:focus-visible]:opacity-100',
    cls
  )}
>
  <Button variant="ghost" size="icon-sm" class="rounded-full" aria-label="Reply" title="Reply" onclick={onreply}><Reply /></Button>
  <Popover.Root bind:open>
    <Popover.Trigger>
      {#snippet child({ props })}
        <Button {...props} variant="ghost" size="icon-sm" class="rounded-full" aria-label="React" title="React"><SmilePlus /></Button>
      {/snippet}
    </Popover.Trigger>
    <Popover.Content side="top" sideOffset={6} class="flex w-auto max-w-[calc(100vw-1rem)] flex-row flex-wrap items-center gap-0.5 rounded-3xl p-1" aria-label="React">
      {#each emojiChoices(own) as c (c.emoji)}
        {@const given = !!own && sameEmoji(own, c.emoji)}
        <Button
          variant="ghost"
          size="icon"
          class={cn('rounded-full text-lg', given && 'bg-primary/20 ring-1 ring-primary')}
          aria-pressed={given}
          aria-label={c.name}
          title={given ? 'Take it off' : c.name}
          onclick={() => pick(c.emoji)}
        >
          {c.emoji}
        </Button>
      {/each}
      <EmojiPopover onpick={pick} once>
        {#snippet trigger(props)}
          <Button {...props} variant="ghost" size="icon" class="rounded-full text-muted-foreground" aria-label="More emojis" title="More emojis">
            <Plus />
          </Button>
        {/snippet}
      </EmojiPopover>
    </Popover.Content>
  </Popover.Root>
</div>
