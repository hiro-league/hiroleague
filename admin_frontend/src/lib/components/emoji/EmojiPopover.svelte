<script lang="ts">
  // A picker of emojis over the button that opens it. The picker and its list load at the first opening, from Hiro
  // itself (the picker's own default is a copy on the internet).
  // Built from: shadcn's Popover, and the emoji-picker-element package (shadcn-svelte-extras has a picker too, but it
  // draws all of its emojis at once, from a list last updated in April 2024).
  import type { Snippet } from 'svelte';
  import { mode } from 'mode-watcher';
  import * as Popover from '$kit/components/ui/popover/index.js';
  import Loading from '$kit/ui/loading.svelte';
  import Notice from '$kit/ui/notice.svelte';

  type Props = {
    onpick: (emoji: string) => void;
    /** After it closes. */
    onclose?: () => void;
    /** Close at the first pick; off to pick several. */
    once?: boolean;
    side?: 'top' | 'bottom';
    disabled?: boolean;
    /** The button, given the props that make it open the picker. */
    trigger: Snippet<[Record<string, unknown>]>;
  };
  let { onpick, onclose, once = false, side = 'top', disabled = false, trigger }: Props = $props();

  let open = $state(false);

  const load = async () => {
    const [{ Picker }, list] = await Promise.all([
      import('emoji-picker-element'),
      import('emoji-picker-element-data/en/emojibase/data.json?url')
    ]);
    return { Picker, dataSource: list.default };
  };

  const picker = ({ Picker, dataSource }: Awaited<ReturnType<typeof load>>) => (host: HTMLElement) => {
    const el = new Picker({ dataSource });
    el.addEventListener('emoji-click', (e) => {
      if (!e.detail.unicode) return;
      onpick(e.detail.unicode);
      if (once) open = false;
    });
    host.append(el);
    return () => el.remove();
  };
</script>

<Popover.Root bind:open onOpenChange={(now) => !now && onclose?.()}>
  <Popover.Trigger {disabled}>
    {#snippet child({ props })}{@render trigger(props)}{/snippet}
  </Popover.Trigger>
  <Popover.Content {side} align="start" sideOffset={10} class="w-auto max-w-[calc(100vw-1rem)] overflow-hidden p-0" onCloseAutoFocus={(e) => onclose && e.preventDefault()}>
    {#await load()}
      <Loading label="Loading emojis…" class="p-4" />
    {:then loaded}
      <div class={['picker', mode.current === 'light' ? 'light' : 'dark']} {@attach picker(loaded)}></div>
    {:catch}
      <Notice title="Could not load the emojis" />
    {/await}
  </Popover.Content>
</Popover.Root>

<style>
  .picker :global(emoji-picker) {
    --background: var(--popover);
    --border-size: 0;
    --border-color: var(--border);
    --button-hover-background: var(--accent);
    --button-active-background: var(--accent);
    --indicator-color: var(--primary);
    --input-border-color: var(--input);
    --input-font-color: var(--foreground);
    --input-placeholder-color: var(--muted-foreground);
    --category-font-color: var(--muted-foreground);
    --outline-color: var(--ring);
    width: 22rem;
    max-width: 100%;
    height: min(22rem, 50vh);
  }
</style>
