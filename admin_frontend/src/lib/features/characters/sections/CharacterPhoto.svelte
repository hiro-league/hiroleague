<script lang="ts">
  /** A character's photo, and the button that picks another one (the crop dialog opens next). */
  import { ImageIcon, Upload } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';

  interface Props {
    photo: string | null | undefined;
    onPick: (event: Event) => void;
  }
  let { photo, onPick }: Props = $props();

  let input = $state<HTMLInputElement | null>(null);
</script>

<input class="hidden" type="file" accept="image/*" bind:this={input} onchange={onPick} />
<button
  type="button"
  aria-label="Change the photo"
  class="overflow-hidden rounded-md border bg-muted/30 p-0 text-left ring-offset-background transition hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
  onclick={() => input?.click()}
>
  {#if photo}
    <img class="size-36 object-cover sm:size-40" src={photo} alt="" />
  {:else}
    <span class="grid size-36 place-items-center text-muted-foreground sm:size-40">
      <ImageIcon size={40} />
    </span>
  {/if}
</button>
<Button variant="outline" class="w-full max-w-40" onclick={() => input?.click()}>
  <Upload size={15} /> Photo
</Button>
