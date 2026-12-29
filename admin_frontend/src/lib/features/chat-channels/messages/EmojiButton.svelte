<script lang="ts">
  // The emojis of the message box: a button that opens the picker over it, to add as many as one likes.
  import { Smile } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import EmojiPopover from '$lib/components/emoji/EmojiPopover.svelte';

  type Props = {
    onpick: (emoji: string) => void;
    /** After it closes: back to the words. */
    onclose: () => void;
    disabled?: boolean;
  };
  let { onpick, onclose, disabled = false }: Props = $props();
</script>

<EmojiPopover {onpick} {onclose} {disabled}>
  {#snippet trigger(props)}
    <Button {...props} variant="ghost" size="icon-lg" class="rounded-full text-muted-foreground" aria-label="Emojis" title="Emojis">
      <Smile class="size-5" />
    </Button>
  {/snippet}
</EmojiPopover>
